import hashlib
import io
import time
import uuid

import pytest
from PIL import Image

import app as app_module
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository
from platform_core.training_selection_reference import (
    read_selection,
    replay_selection_request,
    selection_request_scope,
)


@pytest.fixture
def isolated_task_runtime(tmp_path, monkeypatch):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    monkeypatch.setattr(app_module, "_SHARED_TASK_REPOSITORY", repository)
    monkeypatch.setattr(app_module, "_SHARED_TASK_ARTIFACTS", artifacts)
    return repository, artifacts


def _new_project(client, prefix="v61"):
    response = client.post(
        "/api/projects",
        json={
            "name": f"{prefix}-{uuid.uuid4().hex[:8]}",
            "description": "isolated v61 AI material selection fixture",
            "labels": [
                {"code": "fire", "display_name": "明火"},
                {"code": "smoke", "display_name": "烟雾"},
            ],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _upload(client, project_id, filename):
    payload = io.BytesIO()
    Image.new("RGB", (64, 48), "#dbeafe").save(payload, format="JPEG")
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", (filename, payload.getvalue(), "image/jpeg"))],
        data={"dataset_id": "default"},
    )
    assert response.status_code == 200, response.text
    return response.json()["uploaded"][0]


def _box(label="fire"):
    return {"id": f"box-{label}", "label": label, "x1": 4, "y1": 5, "x2": 40, "y2": 40}


def _members_digest(ids):
    digest = hashlib.sha256()
    for image_id in sorted(ids):
        digest.update((image_id + "\0").encode())
    return digest.hexdigest()


def _browse_params(filters):
    params = {"reader_view": "true", "page": 1, "page_size": 2}
    for key, value in filters.items():
        if key == "labels":
            params["label"] = value
        elif key == "storage_source_id":
            params["storage_source_id"] = value
        elif isinstance(value, bool):
            params[key] = "true" if value else "false"
        elif value is not None:
            params[key] = value
    return params


def test_v61_filtered_freeze_matches_canonical_directory_across_pages_and_preserves_v60(
    client, monkeypatch,
):
    project_id = _new_project(client)
    positives = [_upload(client, project_id, f"alpha-fire-{index}.jpg") for index in range(3)]
    smoke = _upload(client, project_id, "alpha-smoke.jpg")
    legacy = _upload(client, project_id, "alpha-historical-zero-box.jpg")
    negative = _upload(client, project_id, "alpha-negative.jpg")
    unannotated = _upload(client, project_id, "alpha-unannotated.jpg")
    for row in positives:
        app_module.write_annotation(project_id, row["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, smoke["id"], [_box("smoke")], "annotated", annotation_scope=["smoke"])
    app_module.write_annotation(project_id, legacy["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, negative["id"], [], "confirmed_empty", annotation_scope=["fire"])

    other_project = _new_project(client, "v61-other")
    other = _upload(client, other_project, "alpha-fire-other-project.jpg")
    app_module.write_annotation(other_project, other["id"], [_box()], "annotated", annotation_scope=["fire"])

    repository = app_module.material_store(project_id)
    fields = {
        "dataset_id": "ds-a",
        "quality_status": "issue",
        "processing_status": "processed",
        "storage_source_id": "src-a",
    }
    patches = {}
    for index, row in enumerate(positives):
        patches[row["id"]] = {**fields, "labels": ["fire"], "created_at": f"2026-01-02T00:00:0{index + 1}Z"}
    patches[smoke["id"]] = {**fields, "labels": ["smoke"], "created_at": "2026-01-03T00:00:01Z"}
    patches[legacy["id"]] = {
        **fields,
        "labels": ["fire"],
        "created_at": "2026-01-03T00:00:02Z",
        "box_count": 0,
        "annotated": True,
        "annotation_state": "annotated",
    }
    patches[negative["id"]] = {**fields, "labels": ["fire"], "created_at": "2026-01-03T00:00:03Z"}
    patches[unannotated["id"]] = {**fields, "labels": ["fire"], "created_at": "2026-01-03T00:00:04Z"}
    repository.patch(patches)
    revision = repository.current_revision()

    filters = {
        "query": "alpha",
        "labels": ["fire"],
        "annotation_state": "annotated",
        "sample_kind": "positive",
        "storage_source_id": ["src-a"],
        "processing_status": "processed",
        "annotated": True,
        "quality_status": "issue",
        "created_from": "2026-01-01",
        "created_to": "2026-01-31",
        "dataset_id": "ds-a",
    }
    base = f"/api/v61/projects/{project_id}/materials"
    first_page = client.get(base, params=_browse_params(filters))
    second_page = client.get(base, params={**_browse_params(filters), "page": 2})
    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["total"] == 3
    assert first_page.json()["total_pages"] == 2
    browsed = [_browse_params(filters)]
    del browsed[0]["reader_view"], browsed[0]["page"], browsed[0]["page_size"]
    ids_response = client.get(base + "/ids", params={**browsed[0], "narrow": "true", "limit": 1000})
    assert ids_response.status_code == 200, ids_response.text
    expected_ids = {row["id"] for row in positives}
    assert set(ids_response.json()["items"]) == expected_ids
    assert first_page.json()["items"][0]["id"] not in {legacy["id"], negative["id"], unannotated["id"], other["id"]}

    from platform_core.material_repository import MaterialRepository

    original_iter = MaterialRepository.iter_filtered_ids
    scan_cursors = []

    def small_page_scan(self, filter_value, cursor=None, limit=500, *, include_total=True):
        scan_cursors.append(cursor)
        return original_iter(self, filter_value, cursor=cursor, limit=2, include_total=include_total)

    monkeypatch.setattr(MaterialRepository, "iter_filtered_ids", small_page_scan)
    request_id = str(uuid.uuid4())
    response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": request_id, "expected_repository_revision": revision,
              "filters": filters},
    )
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert len(scan_cursors) == 2
    assert receipt["request_id"] == request_id
    assert receipt["project_id"] == project_id
    assert receipt["count"] == len(expected_ids)
    assert receipt["repository_revision"] == revision
    assert receipt["mode"] == "filtered"
    assert receipt["sha256"] == _members_digest(expected_ids)
    assert sum(receipt["state_counts"].values()) == len(expected_ids)
    assert receipt["state_counts"]["partial"] == len(expected_ids)
    assert set(read_selection(app_module.DATA_DIR, receipt["selection_ref"],
                              {"project_id": project_id, "purpose": "ai_annotation"})) == expected_ids
    scope = selection_request_scope(app_module.DATA_DIR, receipt["selection_ref"])
    assert scope["version"] == 1
    assert scope["mode"] == "filtered"
    assert scope["actor"] == "isolated-test"
    assert scope["filters"]["sample_kind"] == "positive"
    assert scope["filters"]["labels"] == ["fire"]
    assert scope["repository_revision"] == revision
    assert "selection_purpose" not in scope
    replay = replay_selection_request(app_module.DATA_DIR, request_id)
    assert replay["context"] == {"project_id": project_id, "purpose": "ai_annotation"}
    assert replay["selection_ref"] == receipt["selection_ref"]

    # Old v60 freeze has no sample_kind and keeps its captured annotated
    # semantics: the historical zero-box row remains in the annotated superset.
    legacy_freeze = client.post(
        f"/api/v60/projects/{project_id}/annotation-selections",
        json={"query": "alpha", "labels": ["fire"], "annotation_state": "annotated",
              "image_ids": [], "excluded_image_ids": []},
    )
    assert legacy_freeze.status_code == 200, legacy_freeze.text
    assert legacy_freeze.json()["count"] == 4
    assert set(read_selection(app_module.DATA_DIR, legacy_freeze.json()["selection_ref"],
                              {"project_id": project_id, "purpose": "ai_annotation"})) == (
        expected_ids | {legacy["id"]}
    )

    # A different label/keyword combination uses the same canonical filter.
    smoke_filters = {"query": "alpha", "labels": ["smoke"], "annotation_state": "annotated", "sample_kind": "positive"}
    smoke_browse = client.get(base + "/ids", params={"query": "alpha", "label": "smoke",
                                                     "annotation_state": "annotated", "sample_kind": "positive"})
    assert set(smoke_browse.json()["items"]) == {smoke["id"]}
    smoke_freeze = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "filters": smoke_filters},
    )
    assert smoke_freeze.status_code == 200, smoke_freeze.text
    assert smoke_freeze.json()["count"] == 1
    assert set(read_selection(app_module.DATA_DIR, smoke_freeze.json()["selection_ref"],
                              {"project_id": project_id, "purpose": "ai_annotation"})) == {smoke["id"]}

    # Existing explicit exclusions are bound as baseline exclusions while the
    # filtered baseline manifest still contains the complete canonical directory.
    excluded_request_id = str(uuid.uuid4())
    excluded_freeze = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": excluded_request_id,
              "expected_repository_revision": revision, "filters": filters,
              "excluded_image_ids": [positives[1]["id"]]},
    )
    assert excluded_freeze.status_code == 200, excluded_freeze.text
    excluded_receipt = excluded_freeze.json()
    assert excluded_receipt["count"] == 3
    assert excluded_receipt["excluded_count"] == 1
    assert excluded_receipt["effective_count"] == 2
    excluded_scope = selection_request_scope(app_module.DATA_DIR, excluded_receipt["selection_ref"])
    assert excluded_scope["excluded_count"] == 1
    assert set(read_selection(app_module.DATA_DIR, excluded_receipt["selection_ref"],
                              {"project_id": project_id, "purpose": "ai_annotation"})) == expected_ids


def test_v61_edited_delta_restore_append_idempotency_revision_and_conflicts(client, monkeypatch):
    project_id = _new_project(client, "v61-edit")
    baseline = [_upload(client, project_id, f"base-{letter}.jpg") for letter in "abc"]
    for row in baseline:
        app_module.write_annotation(project_id, row["id"], [_box()], "annotated", annotation_scope=["fire"])
    added = [_upload(client, project_id, f"delta-{letter}.jpg") for letter in "de"]
    other_project = _new_project(client, "v61-foreign")
    foreign = _upload(client, other_project, "foreign-positive.jpg")
    app_module.write_annotation(other_project, foreign["id"], [_box()], "annotated", annotation_scope=["fire"])
    repo = app_module.material_store(project_id)
    revision = repo.current_revision()
    context = {"project_id": project_id, "purpose": "ai_annotation"}

    base_filters = {"query": "base-", "labels": ["fire"], "sample_kind": "positive"}
    baseline_id = str(uuid.uuid4())
    baseline_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": baseline_id, "expected_repository_revision": revision,
              "filters": base_filters},
    )
    assert baseline_response.status_code == 200, baseline_response.text
    baseline_receipt = baseline_response.json()
    a, b, c = [row["id"] for row in baseline]
    d, e = [row["id"] for row in added]
    baseline_ids = {a, b, c}
    assert baseline_receipt["count"] == 3
    assert set(read_selection(app_module.DATA_DIR, baseline_receipt["selection_ref"], context)) == baseline_ids
    assert read_selection(app_module.DATA_DIR, baseline_receipt["selection_ref"], context) == sorted(baseline_ids)

    first_id = str(uuid.uuid4())
    first_payload = {
        "mode": "edited", "request_id": first_id, "expected_repository_revision": revision,
        "previous_ref": baseline_receipt["selection_ref"], "excluded_image_ids": [b, b],
        "added_image_ids": [d, e, d],
    }
    first_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections", json=first_payload,
    )
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    first_ids = {a, c, d, e}
    assert first["count"] == 4
    assert first["mode"] == "edited"
    assert first["previous_ref"] == baseline_receipt["selection_ref"]
    assert first["added_count"] == 2
    assert first["excluded_count"] == 1
    assert first["baseline_sha256"] == _members_digest(baseline_ids)
    assert first["sha256"] == _members_digest(first_ids)
    assert sum(first["state_counts"].values()) == 4
    assert set(read_selection(app_module.DATA_DIR, first["selection_ref"], context)) == first_ids
    assert set(read_selection(app_module.DATA_DIR, baseline_receipt["selection_ref"], context)) == baseline_ids
    first_scope = selection_request_scope(app_module.DATA_DIR, first["selection_ref"])
    assert first_scope["mode"] == "edited"
    assert first_scope["actor"] == "isolated-test"
    assert first_scope["previous_ref"] == baseline_receipt["selection_ref"]
    assert first_scope["version"] == 1
    assert first_scope["repository_revision"] == revision
    assert first_scope["added_sha256"] == _members_digest([d, e])
    assert first_scope["excluded_sha256"] == _members_digest([b])
    assert "selection_purpose" not in first_scope
    derived_metadata = replay_selection_request(app_module.DATA_DIR, first_id)
    assert derived_metadata["count"] == 4
    assert derived_metadata["request_scope"]["previous_ref"] == baseline_receipt["selection_ref"]

    # Lost-response recovery by request ID returns the original receipt and
    # idempotent replay returns the exact same reference; changed content with
    # the same request ID is refused.
    recovered = client.get(f"/api/v61/projects/{project_id}/annotation-selections/by-request/{first_id}")
    assert recovered.status_code == 200, recovered.text
    assert recovered.json() == first
    replay_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections", json=first_payload,
    )
    assert replay_response.status_code == 200, replay_response.text
    assert replay_response.json() == first
    changed_payload = {**first_payload, "added_image_ids": [e]}
    conflict_replay = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections", json=changed_payload,
    )
    assert conflict_replay.status_code == 409, conflict_replay.text

    # Restore B by omitting it from the exclusion set and cancel added D by
    # omitting it from the new explicit additions (previous_ref remains the
    # original baseline, never the first derived result).
    second_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "previous_ref": baseline_receipt["selection_ref"],
              "added_image_ids": [e, e], "excluded_image_ids": []},
    )
    assert second_response.status_code == 200, second_response.text
    second = second_response.json()
    assert set(read_selection(app_module.DATA_DIR, second["selection_ref"], context)) == {a, b, c, e}
    assert second["count"] == 4
    assert set(read_selection(app_module.DATA_DIR, first["selection_ref"], context)) == first_ids
    assert set(read_selection(app_module.DATA_DIR, baseline_receipt["selection_ref"], context)) == baseline_ids

    # The semantic guards reject baseline-as-addition, non-baseline exclusion,
    # cross-project addition and an empty final selection without publishing.
    rejected = [
        {"added_image_ids": [a], "excluded_image_ids": []},
        {"added_image_ids": [], "excluded_image_ids": [d]},
        {"added_image_ids": [foreign["id"]], "excluded_image_ids": []},
        {"added_image_ids": [], "excluded_image_ids": [a, b, c]},
    ]
    for extra in rejected:
        rejected_id = str(uuid.uuid4())
        rejected_response = client.post(
            f"/api/v61/projects/{project_id}/annotation-selections",
            json={"mode": "edited", "request_id": rejected_id, "expected_repository_revision": revision,
                  "previous_ref": baseline_receipt["selection_ref"], **extra},
        )
        assert rejected_response.status_code == 409, rejected_response.text
        assert replay_selection_request(app_module.DATA_DIR, rejected_id) is None
        assert client.get(
            f"/api/v61/projects/{project_id}/annotation-selections/by-request/{rejected_id}"
        ).status_code == 404

    # An edited request may only point at the original filtered baseline.
    derived_parent_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "previous_ref": first["selection_ref"], "added_image_ids": [], "excluded_image_ids": []},
    )
    assert derived_parent_response.status_code == 409, derived_parent_response.text

    # New matching material bumps the repository. Old observed revision is
    # refused; a fresh observation may add an explicit existing material but
    # never auto-implies the newly matched row into the original baseline.
    fresh = _upload(client, project_id, "base-fresh.jpg")
    app_module.write_annotation(project_id, fresh["id"], [_box()], "annotated", annotation_scope=["fire"])
    repository = app_module.material_store(project_id)
    repository.patch({fresh["id"]: {"labels": ["fire"]}})
    new_revision = repository.current_revision()
    assert new_revision != revision
    current_ids = client.get(
        f"/api/v61/projects/{project_id}/materials/ids",
        params={"query": "base-", "label": "fire", "sample_kind": "positive", "limit": 1000},
    )
    assert current_ids.status_code == 200, current_ids.text
    assert set(current_ids.json()["items"]) == baseline_ids | {fresh["id"]}
    stale_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "previous_ref": baseline_receipt["selection_ref"],
              "added_image_ids": [e], "excluded_image_ids": [b]},
    )
    assert stale_response.status_code == 409, stale_response.text
    fresh_response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": new_revision,
              "previous_ref": baseline_receipt["selection_ref"],
              "added_image_ids": [e], "excluded_image_ids": [b]},
    )
    assert fresh_response.status_code == 200, fresh_response.text
    fresh_receipt = fresh_response.json()
    assert fresh_receipt["repository_revision"] == new_revision
    final_ids = set(read_selection(app_module.DATA_DIR, fresh_receipt["selection_ref"], context))
    assert final_ids == {a, c, e}
    assert fresh["id"] not in final_ids
    assert baseline_receipt["selection_ref"] is not None
    assert set(read_selection(app_module.DATA_DIR, baseline_receipt["selection_ref"], context)) == baseline_ids

    # Identity is bound to the authenticated actor, project and v61 type.
    with monkeypatch.context() as scoped:
        scoped.setattr(app_module, "_material_governance_actor", lambda *args, **kwargs: {"actor_id": "another-user"})
        assert client.get(
            f"/api/v61/projects/{project_id}/annotation-selections/by-request/{first_id}"
        ).status_code == 404
        actor_conflict = client.post(
            f"/api/v61/projects/{project_id}/annotation-selections", json=first_payload,
        )
        assert actor_conflict.status_code == 409, actor_conflict.text
    assert client.get(
        f"/api/v61/projects/{other_project}/annotation-selections/by-request/{first_id}"
    ).status_code == 404
    assert client.get(
        f"/api/v61/projects/{project_id}/annotation-selections/by-request/{uuid.uuid4()}"
    ).status_code == 404

    # A same-UUID selection for another purpose is not readable or reusable
    # through the v61 AI by-request / POST interfaces.
    from platform_core.training_selection_reference import freeze_selection

    foreign_request_id = str(uuid.uuid4())
    foreign_selection = freeze_selection(
        app_module.DATA_DIR, {"project_id": project_id, "purpose": "training_test"},
        [a], request_id=foreign_request_id, request_scope='{"version":1,"request_type":"training"}',
    )
    assert client.get(
        f"/api/v61/projects/{project_id}/annotation-selections/by-request/{foreign_request_id}"
    ).status_code == 404
    wrong_type = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": foreign_request_id, "expected_repository_revision": new_revision,
              "previous_ref": baseline_receipt["selection_ref"],
              "added_image_ids": [], "excluded_image_ids": []},
    )
    assert wrong_type.status_code == 409, wrong_type.text
    assert read_selection(app_module.DATA_DIR, foreign_selection["selection_ref"],
                          {"project_id": project_id, "purpose": "training_test"}) == [a]


def test_v61_request_shapes_empty_filtered_and_missing_by_request_are_explicit(client):
    project_id = _new_project(client, "v61-shape")
    material = _upload(client, project_id, "shape-positive.jpg")
    app_module.write_annotation(project_id, material["id"], [_box()], "annotated", annotation_scope=["fire"])
    revision = app_module.material_store(project_id).current_revision()
    endpoint = f"/api/v61/projects/{project_id}/annotation-selections"
    request_id = str(uuid.uuid4())
    filtered = {"mode": "filtered", "request_id": request_id, "expected_repository_revision": revision,
                "filters": {"sample_kind": "positive"}}
    bad_shapes = [
        {**filtered, "filters": {"partial_labels": ["fire"]}},
        {**filtered, "previous_ref": "x"},
        {"mode": "edited", "request_id": request_id, "expected_repository_revision": revision,
         "previous_ref": "x", "filters": {}},
        {**filtered, "unexpected": True},
        {**filtered, "request_id": "not-a-uuid"},
        {**filtered, "expected_repository_revision": True},
        {**filtered, "expected_repository_revision": -1},
        {"mode": "unknown", "request_id": request_id, "expected_repository_revision": revision},
        {"mode": "filtered", "request_id": request_id, "expected_repository_revision": revision},
    ]
    for payload in bad_shapes:
        response = client.post(endpoint, json=payload)
        assert response.status_code == 422, response.text
        assert replay_selection_request(app_module.DATA_DIR, request_id) is None or response.status_code == 422

    empty_filter = {"query": "there-is-no-such-material"}
    empty = client.post(endpoint, json={**filtered, "filters": empty_filter})
    assert empty.status_code == 409, empty.text
    assert replay_selection_request(app_module.DATA_DIR, request_id) is None
    not_in_filter = client.post(endpoint, json={**filtered, "filters": empty_filter,
                                                "excluded_image_ids": [material["id"]]})
    assert not_in_filter.status_code == 409, not_in_filter.text
    stale = client.post(endpoint, json={**filtered, "expected_repository_revision": revision + 1})
    assert stale.status_code == 409, stale.text
    assert client.get(f"{endpoint}/by-request/{request_id}").status_code == 404
    assert client.get(f"{endpoint}/by-request/not-a-uuid").status_code == 404


def test_v61_partial_and_legacy_zip_filters_reuse_catalog_normalization(client, monkeypatch):
    project_id = _new_project(client, "v61-partial")
    partial = _upload(client, project_id, "partial-fire-only.jpg")
    complete = _upload(client, project_id, "complete-all-labels.jpg")
    zipped = _upload(client, project_id, "legacy-zip-member.jpg")
    app_module.write_annotation(project_id, partial["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, complete["id"], [_box()], "annotated", annotation_scope=["*"])
    base = f"/api/v61/projects/{project_id}/materials"
    partial_ids = client.get(base + "/ids", params={"annotation_state": "partial", "limit": 1000})
    assert partial_ids.status_code == 200, partial_ids.text
    assert set(partial_ids.json()["items"]) == {partial["id"]}

    revision = app_module.material_store(project_id).current_revision()
    partial_freeze = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "filters": {"annotation_state": "partial"}},
    )
    assert partial_freeze.status_code == 200, partial_freeze.text
    assert partial_freeze.json()["count"] == 1
    assert set(read_selection(app_module.DATA_DIR, partial_freeze.json()["selection_ref"], {
        "project_id": project_id, "purpose": "ai_annotation",
    })) == {partial["id"]}

    monkeypatch.setattr(app_module, "v19_read_job", lambda project_id, job_id: {"id": job_id, "status": "done"})
    monkeypatch.setattr(app_module, "v19_read_import_report", lambda *args: {"imported_image_ids": [zipped["id"]]})
    zipped_ids = client.get(base + "/ids", params={"source_batch_id": "abc1234567", "limit": 1000})
    assert zipped_ids.status_code == 200, zipped_ids.text
    assert zipped_ids.json()["items"] == [zipped["id"]]
    zipped_freeze = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "filters": {"source_batch_id": "abc1234567"}},
    )
    assert zipped_freeze.status_code == 200, zipped_freeze.text
    assert zipped_freeze.json()["count"] == 1
    assert set(read_selection(app_module.DATA_DIR, zipped_freeze.json()["selection_ref"], {
        "project_id": project_id, "purpose": "ai_annotation",
    })) == {zipped["id"]}
    assert app_module.material_store(project_id).current_revision() == revision


def test_v61_final_edited_ref_is_consumed_once_by_v60_ai_task_and_not_mutated(
    client, isolated_task_runtime, monkeypatch,
):
    project_id = _new_project(client, "v61-consume")
    base = [_upload(client, project_id, f"consume-base-{letter}.jpg") for letter in "ab"]
    added = _upload(client, project_id, "consume-added.jpg")
    for row in base:
        app_module.write_annotation(project_id, row["id"], [_box()], "annotated", annotation_scope=["fire"])
    repo = app_module.material_store(project_id)
    revision = repo.current_revision()
    frozen = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "filters": {"labels": ["fire"], "sample_kind": "positive"}},
    )
    assert frozen.status_code == 200, frozen.text
    baseline_ref = frozen.json()["selection_ref"]
    final = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "previous_ref": baseline_ref, "excluded_image_ids": [base[0]["id"]],
              "added_image_ids": [added["id"]]},
    )
    assert final.status_code == 200, final.text
    final_ref = final.json()["selection_ref"]
    final_ids = sorted({base[1]["id"], added["id"]})
    monkeypatch.setattr(app_module, "_v35_model_items", lambda: [{
        "id": "model-v61", "name": "visual model", "model_name": "vision-v1",
        "provider_type": "local_openai", "detect_url": "http://vision.local/v1",
    }])
    request_id = f"v61-consumption-{uuid.uuid4().hex[:12]}"
    packet = {
        "request_id": request_id, "selection_ref": final_ref, "image_ids": [],
        "excluded_image_ids": [], "labels_text": "fire", "model_config_id": "model-v61",
    }
    created = client.post(f"/api/v60/projects/{project_id}/annotation-tasks", json=packet)
    assert created.status_code == 202, created.text
    task_id = created.json()["id"]
    document = isolated_task_runtime[1].read_json(task_id, "request.json")
    assert document["image_ids"] == final_ids
    assert document.get("selection_ref") == final_ref
    assert document.get("selection_members_sha256") == _members_digest(final_ids)
    assert document.get("selection_actor") == "isolated-test"
    assert document.get("selection_mode") == "edited"
    assert document.get("selection_project_id") == project_id
    assert document["labels"] == ["fire"]
    replay = client.post(f"/api/v60/projects/{project_id}/annotation-tasks", json=packet)
    assert replay.status_code == 202, replay.text
    assert replay.json()["id"] == task_id
    tasks = isolated_task_runtime[0].list(project_id=project_id, kinds=(TaskKind.AI_ANNOTATION,)).items
    assert [task.task_id for task in tasks] == [task_id]

    # A v61 final reference already encodes the complete member set. Any
    # dynamic legacy add/exclude is outside that contract and must not create
    # a second task or unfreeze evidence.
    for extra in ({"image_ids": [base[1]["id"]]}, {"excluded_image_ids": [base[1]["id"]]}):
        rejected = client.post(
            f"/api/v60/projects/{project_id}/annotation-tasks",
            json={**packet, "request_id": f"v61-extra-{uuid.uuid4().hex[:12]}", **extra},
        )
        assert rejected.status_code == 409, rejected.text
    assert [task.task_id for task in isolated_task_runtime[0].list(
        project_id=project_id, kinds=(TaskKind.AI_ANNOTATION,)
    ).items] == [task_id]

    direct_payload = app_module.AnnotationTaskCreateReq(**packet)
    with pytest.raises(app_module.HTTPException) as missing_owner:
        app_module._annotation_create_payload(project_id, direct_payload)
    assert missing_owner.value.status_code == 409

    foreign_project = _new_project(client, "v61-task-foreign")
    foreign_request = client.post(
        f"/api/v60/projects/{foreign_project}/annotation-tasks",
        json={**packet, "request_id": f"v61-foreign-{uuid.uuid4().hex[:12]}"},
    )
    assert foreign_request.status_code == 409, foreign_request.text

    with monkeypatch.context() as scoped:
        scoped.setattr(app_module, "_material_governance_actor",
                       lambda *args, **kwargs: {"actor_id": "another-user"})
        wrong_actor = client.post(f"/api/v60/projects/{project_id}/annotation-tasks", json=packet)
        assert wrong_actor.status_code == 409, wrong_actor.text
        assert client.get(
            f"/api/v60/projects/{project_id}/annotation-tasks/by-request/{request_id}"
        ).status_code == 404
    assert [task.task_id for task in isolated_task_runtime[0].list(
        project_id=project_id, kinds=(TaskKind.AI_ANNOTATION,)
    ).items] == [task_id]

    # Further editing publishes new immutable references; the accepted task's
    # request and the original final reference remain exactly as admitted.
    after = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "previous_ref": baseline_ref, "added_image_ids": [], "excluded_image_ids": [base[1]["id"]]},
    )
    assert after.status_code == 200, after.text
    assert set(read_selection(app_module.DATA_DIR, final_ref, {
        "project_id": project_id, "purpose": "ai_annotation",
    })) == set(final_ids)
    assert isolated_task_runtime[1].read_json(task_id, "request.json")["image_ids"] == final_ids

    # Confirmation bound the observed library revision. A subsequent upload
    # invalidates that confirmation path for new task submissions; it never
    # rewrites the already-admitted task or freezes a new scope automatically.
    _upload(client, project_id, "consume-after-confirm.jpg")
    assert app_module.material_store(project_id).current_revision() != revision
    replay_after_update = client.post(
        f"/api/v60/projects/{project_id}/annotation-tasks", json=packet,
    )
    assert replay_after_update.status_code == 202, replay_after_update.text
    assert replay_after_update.json()["id"] == task_id
    assert client.get(
        f"/api/v60/projects/{project_id}/annotation-tasks/by-request/{request_id}"
    ).json()["id"] == task_id
    stale_task = client.post(
        f"/api/v60/projects/{project_id}/annotation-tasks",
        json={**packet, "request_id": f"v61-consumption-{uuid.uuid4().hex[:12]}"},
    )
    assert stale_task.status_code == 409, stale_task.text
    assert isolated_task_runtime[1].read_json(task_id, "request.json")["image_ids"] == final_ids


def test_v60_selection_ref_keeps_explicit_add_and_exclude_for_ai_task(
    client, isolated_task_runtime, monkeypatch,
):
    project_id = _new_project(client, "v60-consume")
    rows = [_upload(client, project_id, f"legacy-{letter}.jpg") for letter in "abc"]
    added = _upload(client, project_id, "legacy-added.jpg")
    for row in rows:
        app_module.write_annotation(project_id, row["id"], [_box()], "annotated", annotation_scope=["fire"])
    frozen = client.post(
        f"/api/v60/projects/{project_id}/annotation-selections",
        json={"image_ids": [], "excluded_image_ids": []},
    )
    assert frozen.status_code == 200, frozen.text
    legacy_ref = frozen.json()["selection_ref"]
    assert frozen.json()["count"] == 4
    monkeypatch.setattr(app_module, "_v35_model_items", lambda: [{
        "id": "model-v60", "name": "legacy model", "model_name": "vision-v1",
        "provider_type": "local_openai", "detect_url": "http://vision.local/v1",
    }])
    packet = {
        "request_id": f"v60-consumption-{uuid.uuid4().hex[:12]}",
        "selection_ref": legacy_ref, "image_ids": [added["id"]],
        "excluded_image_ids": [rows[0]["id"]], "labels_text": "fire", "model_config_id": "model-v60",
    }
    response = client.post(f"/api/v60/projects/{project_id}/annotation-tasks", json=packet)
    assert response.status_code == 202, response.text
    document = isolated_task_runtime[1].read_json(response.json()["id"], "request.json")
    assert document["selection_ref"] == legacy_ref
    assert document["image_ids"] == sorted({rows[1]["id"], rows[2]["id"], added["id"]})
    assert "selection_actor" not in document


def test_v61_filtered_scan_detects_revision_change_before_any_manifest_is_published(client, monkeypatch):
    project_id = _new_project(client, "v61-race")
    materials = [_upload(client, project_id, f"race-{index}.jpg") for index in range(3)]
    for row in materials[:2]:
        app_module.write_annotation(project_id, row["id"], [_box()], "annotated", annotation_scope=["fire"])
    repo = app_module.material_store(project_id)
    revision = repo.current_revision()
    from platform_core.material_repository import MaterialRepository

    original = MaterialRepository.iter_filtered_ids
    calls = []

    def racing_scan(self, filter_value, cursor=None, limit=500, *, include_total=True):
        page = original(self, filter_value, cursor=cursor, limit=1, include_total=include_total)
        calls.append(cursor)
        if len(calls) == 1:
            self.patch({materials[2]["id"]: {"quality_status": "issue"}})
        return page

    monkeypatch.setattr(MaterialRepository, "iter_filtered_ids", racing_scan)
    request_id = str(uuid.uuid4())
    response = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": request_id, "expected_repository_revision": revision,
              "filters": {"labels": ["fire"], "sample_kind": "positive"}},
    )
    assert response.status_code == 409, response.text
    assert "发生变化" in response.json()["detail"]
    assert len(calls) == 1
    assert replay_selection_request(app_module.DATA_DIR, request_id) is None
    assert client.get(f"/api/v61/projects/{project_id}/annotation-selections/by-request/{request_id}").status_code == 404


def test_v61_accepted_task_receipt_survives_expired_selection_draft_and_blocks_new_admission(
    client, isolated_task_runtime, monkeypatch,
):
    from platform_core import training_selection_reference as references

    # Move only the clock object used by the selection-reference module. The
    # real system time and the process-wide time.time implementation stay intact.
    monkeypatch.setenv("MC_TRAIN_SELECTION_DRAFT_TTL_SECONDS", "60")
    seconds = {"offset": 0}

    class _SelectionClock:
        def time(self):
            return time.time() + seconds["offset"]

    monkeypatch.setattr(references, "time", _SelectionClock())

    project_id = _new_project(client, "v61-expired-receipt")
    base = [_upload(client, project_id, f"expired-base-{letter}.jpg") for letter in "ab"]
    added = _upload(client, project_id, "expired-added.jpg")
    for row in base:
        app_module.write_annotation(project_id, row["id"], [_box()], "annotated", annotation_scope=["fire"])
    revision = app_module.material_store(project_id).current_revision()
    frozen = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "filtered", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "filters": {"labels": ["fire"], "sample_kind": "positive"}},
    )
    assert frozen.status_code == 200, frozen.text
    final = client.post(
        f"/api/v61/projects/{project_id}/annotation-selections",
        json={"mode": "edited", "request_id": str(uuid.uuid4()), "expected_repository_revision": revision,
              "previous_ref": frozen.json()["selection_ref"], "excluded_image_ids": [base[0]["id"]],
              "added_image_ids": [added["id"]]},
    )
    assert final.status_code == 200, final.text
    final_ref = final.json()["selection_ref"]
    final_ids = sorted({base[1]["id"], added["id"]})
    monkeypatch.setattr(app_module, "_v35_model_items", lambda: [{
        "id": "model-v61", "name": "visual model", "model_name": "vision-v1",
        "provider_type": "local_openai", "detect_url": "http://vision.local/v1",
    }])

    request_id = f"v61-expired-receipt-{uuid.uuid4().hex[:12]}"
    packet = {
        "request_id": request_id, "selection_ref": final_ref, "image_ids": [],
        "excluded_image_ids": [], "labels_text": "fire", "model_config_id": "model-v61",
    }
    endpoint = f"/api/v60/projects/{project_id}/annotation-tasks"
    created = client.post(endpoint, json=packet)
    assert created.status_code == 202, created.text
    task_id = created.json()["id"]
    repository, artifacts = isolated_task_runtime
    before = artifacts.read_json(task_id, "request.json")
    assert before["image_ids"] == final_ids
    assert before["selection_ref"] == final_ref
    assert before["selection_members_sha256"] == _members_digest(final_ids)
    assert before["selection_actor"] == "isolated-test"
    assert before["selection_mode"] == "edited"
    assert before["selection_project_id"] == project_id
    assert before["selection_request_id"] == final.json()["request_id"]
    assert before["selection_repository_revision"] == revision
    assert [task.task_id for task in repository.list(
        project_id=project_id, kinds=(TaskKind.AI_ANNOTATION,)
    ).items] == [task_id]

    # Confirm through the real server read path that the draft itself is expired.
    seconds["offset"] = 120
    with pytest.raises(ValueError, match="冻结素材选择已过期"):
        read_selection(app_module.DATA_DIR, final_ref, {"project_id": project_id, "purpose": "ai_annotation"})

    replay = client.post(endpoint, json=packet)
    assert replay.status_code == 202, replay.text
    assert replay.json()["id"] == task_id
    assert replay.json()["idempotent"] is True
    assert artifacts.read_json(task_id, "request.json") == before
    assert [task.task_id for task in repository.list(
        project_id=project_id, kinds=(TaskKind.AI_ANNOTATION,)
    ).items] == [task_id]

    receipt = client.get(f"{endpoint}/by-request/{request_id}")
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["id"] == task_id

    with monkeypatch.context() as scoped:
        scoped.setattr(app_module, "_material_governance_actor",
                       lambda *args, **kwargs: {"actor_id": "another-user"})
        assert client.post(endpoint, json=packet).status_code == 409
        assert client.get(f"{endpoint}/by-request/{request_id}").status_code == 404
    conflict = client.post(endpoint, json={**packet, "labels_text": "smoke"})
    assert conflict.status_code == 409, conflict.text
    assert "已绑定不同配置" in conflict.text

    new_request_id = f"v61-expired-new-{uuid.uuid4().hex[:12]}"
    rejected = client.post(endpoint, json={**packet, "request_id": new_request_id})
    assert rejected.status_code == 409, rejected.text
    assert "冻结素材选择已过期" in rejected.text
    new_task_id = app_module._annotation_create_id(project_id, new_request_id)
    assert repository.get(new_task_id) is None
    assert not artifacts.artifact_path(new_task_id, "request.json").exists()
    assert client.get(f"{endpoint}/by-request/{new_request_id}").status_code == 404
    assert [task.task_id for task in repository.list(
        project_id=project_id, kinds=(TaskKind.AI_ANNOTATION,)
    ).items] == [task_id]
    assert artifacts.read_json(task_id, "request.json") == before

    # Incomplete or contradictory persisted v61 evidence must not fall through
    # as a legacy v60 reference or be repaired from the incoming packet.
    incomplete = {key: value for key, value in before.items() if key != "selection_project_id"}
    for broken in (
        {**before, "selection_actor": "another-user"},
        {**before, "selection_mode": "v60"},
        {**before, "selection_members_sha256": "not-a-digest"},
        {**before, "selection_repository_revision": True},
        incomplete,
    ):
        artifacts.atomic_write_json(task_id, "request.json", broken)
        denied = client.post(endpoint, json=packet)
        assert denied.status_code == 409, denied.text
    artifacts.atomic_write_json(task_id, "request.json", before)
