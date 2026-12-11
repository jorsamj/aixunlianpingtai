import pytest


def _manual_box(label="fire", *, x1=10):
    return {"label": label, "x1": x1, "y1": 10, "x2": 80, "y2": 90}


def _save_fields(client, pid, image_id):
    current = client.get(f"/api/projects/{pid}/annotations/{image_id}").json()
    return {
        "expected_version": current["annotation"]["version"],
        "source_content_sha256": current["image"]["content_sha256"],
    }


def test_ordinary_manual_save_preserves_existing_review_scope(client, seeded_project):
    import app as app_module

    pid, image = seeded_project
    repository = app_module._v50_annotation_repository(pid)
    initial = repository.upsert(
        image["id"], [_manual_box()], "annotated", annotation_scope=["fire"],
    )
    current = app_module.material_store(pid).get(image["id"])

    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [_manual_box(x1=12)],
            "expected_version": initial["version"],
            "source_content_sha256": current["content_sha256"],
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["annotation"]["annotation_scope"] == ["fire"]
    assert body["reviewed_label_codes_added"] == []


def test_explicit_review_adds_only_selected_labels(client, seeded_project):
    import app as app_module

    pid, image = seeded_project
    repository = app_module._v50_annotation_repository(pid)
    initial = repository.upsert(
        image["id"], [_manual_box()], "annotated", annotation_scope=["fire"],
    )
    current = app_module.material_store(pid).get(image["id"])

    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [_manual_box()],
            "expected_version": initial["version"],
            "source_content_sha256": current["content_sha256"],
            "reviewed_label_codes": ["smoke"],
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["annotation"]["annotation_scope"] == ["fire", "smoke"]
    assert body["reviewed_label_codes_added"] == ["smoke"]


def test_confirmed_ai_empty_supplement_updates_historical_positive_gt(client, seeded_project, tmp_path):
    """Isolated end-to-end formal write: existing boxes survive scope-only review."""
    import app as app_module
    from platform_core.annotation_candidates import CandidateDecision, CandidateStore
    from platform_core.annotation_task_service import commit_candidate_decisions
    from platform_core.task_runtime import ArtifactStore

    pid, image = seeded_project
    original_boxes = [_manual_box("fire")]
    repository = app_module._v50_annotation_repository(pid)
    before = repository.upsert(
        image["id"], original_boxes, "annotated", annotation_scope=["fire"],
    )
    material = app_module.material_store(pid).get(image["id"])
    task_id = "isolated-supplement-review"
    store = CandidateStore(ArtifactStore(tmp_path), task_id=task_id)
    store.initialize(labels=["smoke"], total_images=1)
    store.append_items([{
        "image_id": image["id"], "status": "empty", "boxes": [],
        "source_content_sha256": material["content_sha256"],
    }])
    store.apply_decisions([CandidateDecision(image_id=image["id"], accepted=True)])

    result = commit_candidate_decisions(
        pid, task_id, store, overwrite=False, review_scope=["smoke"],
    )

    after = repository.get(image["id"])
    assert result["boxes_added"] == 0
    assert after["version"] > before["version"]
    assert after["boxes"] == before["boxes"]
    assert after["annotation_scope"] == ["fire", "smoke"]
    assert store.get_commit_summaries([image["id"]])[image["id"]]["gt_write_performed"] is True


@pytest.mark.parametrize("reviewed", [["*"], ["retired-label"]])
def test_explicit_review_rejects_invalid_scope_without_writing(
    client, seeded_project, reviewed,
):
    import app as app_module

    pid, image = seeded_project
    repository = app_module._v50_annotation_repository(pid)
    initial = repository.upsert(
        image["id"], [_manual_box()], "annotated", annotation_scope=["fire"],
    )
    current = app_module.material_store(pid).get(image["id"])

    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [_manual_box()],
            "expected_version": initial["version"],
            "source_content_sha256": current["content_sha256"],
            "reviewed_label_codes": reviewed,
        },
    )

    assert response.status_code in {409, 422}, response.text
    after = repository.get(image["id"])
    assert after["version"] == initial["version"]
    assert after["content_digest"] == initial["content_digest"]


def test_explicit_review_rejects_stale_material_generation_without_writing(
    client, seeded_project,
):
    import app as app_module

    pid, image = seeded_project
    repository = app_module._v50_annotation_repository(pid)
    initial = repository.upsert(
        image["id"], [_manual_box()], "annotated", annotation_scope=["fire"],
    )

    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [_manual_box()],
            "expected_version": initial["version"],
            "source_content_sha256": "f" * 64,
            "reviewed_label_codes": ["smoke"],
        },
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "ANNOTATION_MATERIAL_GENERATION_CHANGED"
    after = repository.get(image["id"])
    assert after["version"] == initial["version"]
    assert after["content_digest"] == initial["content_digest"]


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"boxes": [_manual_box()], "source_content_sha256": "a" * 64},
         "ANNOTATION_EXPECTED_VERSION_REQUIRED"),
        ({"boxes": [_manual_box()], "expected_version": 0},
         "ANNOTATION_MATERIAL_GENERATION_REQUIRED"),
    ],
)
def test_ordinary_save_requires_version_and_material_generation(
    client, seeded_project, payload, code,
):
    pid, image = seeded_project
    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}", json=payload,
    )
    assert response.status_code == 422
    assert response.json()["code"] == code


def test_old_annotation_page_cannot_commit_after_dataset_delete_claim(
    client, seeded_project,
):
    import app as app_module

    pid, image = seeded_project
    fields = _save_fields(client, pid, image["id"])
    app_module.material_store(pid).patch({
        image["id"]: {"_dataset_delete_claim": "delete-in-progress"},
    })

    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={"boxes": [_manual_box()], **fields},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "ANNOTATION_MATERIAL_UNAVAILABLE"
    assert app_module.read_annotation(pid, image["id"])["version"] == 1

def test_save_reload_and_thumbnail_summary_match(client, seeded_project):
    pid, image = seeded_project
    saved = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={"boxes": [{"label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 90}], **_save_fields(client, pid, image["id"])},
    )
    assert saved.status_code == 200
    material = saved.json()["image"]
    assert material["labels"] == ["fire"]
    assert material["box_count"] == 1
    assert material["annotation_status"] == "annotated"
    assert saved.json()["annotation"]["annotation_scope"] == []
    reloaded = client.get(f"/api/projects/{pid}/annotations/{image['id']}").json()
    assert reloaded["boxes"] == saved.json()["annotation"]["boxes"]
    listed = client.get(f"/api/projects/{pid}/images?dataset_id=default").json()
    row = next(item for item in listed if item["id"] == image["id"])
    assert row["annotation_preview"] == material["annotation_preview"]


def test_unknown_annotation_label_is_rejected(client, seeded_project):
    pid, image = seeded_project
    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={"boxes": [{"label": "not-in-library", "x1": 1, "y1": 1, "x2": 20, "y2": 20}], **_save_fields(client, pid, image["id"])},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "ANNOTATION_LABEL_NOT_FOUND"



def test_empty_annotation_requires_explicit_no_target_confirmation(client, seeded_project):
    pid, image = seeded_project
    rejected = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={"boxes": [], **_save_fields(client, pid, image["id"])},
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "ANNOTATION_EMPTY_CONFIRMATION_REQUIRED"

    current = client.get(
        f"/api/projects/{pid}/annotations/{image['id']}"
    ).json()
    confirmed = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [],
            "annotation_state": "confirmed_empty",
            "expected_version": current["annotation"]["version"],
            "source_content_sha256": current["image"]["content_sha256"],
            "reviewed_label_codes": ["fire", "smoke"],
        },
    )
    assert confirmed.status_code == 200
    body = confirmed.json()
    assert body["saved_boxes"] == 0
    assert body["annotation"]["boxes"] == []
    assert body["annotation"]["annotation_state"] == "confirmed_empty"
    assert body["annotation"]["annotation_scope"] == ["fire", "smoke"]



def test_manual_save_preserves_ai_provenance_and_derives_mixed_origin(client, seeded_project):
    import app as app_module

    pid, image = seeded_project
    ai_box = {
        "id": "ai-box-1",
        "class_id": 0,
        "label": "fire",
        "x1": 10,
        "y1": 10,
        "x2": 50,
        "y2": 50,
        "source": "ai_candidate_confirmed",
        "source_task_id": "ai-task-1",
        "candidate_id": "candidate-1",
        "confidence": 0.93,
    }
    app_module.write_annotation(
        pid, image["id"], [ai_box],
        annotation_state="annotated",
        annotation_origin="ai_confirmed",
    )

    saved = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [
                {
                    "id": "ai-box-1",
                    "label": "fire",
                    "x1": 12,
                    "y1": 12,
                    "x2": 52,
                    "y2": 52,
                    "source": "manual",
                },
                {
                    "id": "manual-box-1",
                    "label": "fire",
                    "x1": 60,
                    "y1": 20,
                    "x2": 90,
                    "y2": 70,
                    "source": "ai_candidate_confirmed",
                },
            ],
            **_save_fields(client, pid, image["id"]),
        },
    )

    assert saved.status_code == 200
    body = saved.json()
    boxes = {box["id"]: box for box in body["annotation"]["boxes"]}
    assert boxes["ai-box-1"]["source"] == "ai_candidate_confirmed"
    assert boxes["ai-box-1"]["source_task_id"] == "ai-task-1"
    assert boxes["ai-box-1"]["candidate_id"] == "candidate-1"
    assert boxes["manual-box-1"]["source"] == "manual"
    assert body["image"]["annotation_origin"] == "mixed"



def test_annotation_reindex_preserves_legacy_material_provenance():
    import inspect
    import app as app_module

    imported = app_module._annotation_summary_for_material_index(
        [{"id": "legacy", "label": "fire", "class_id": 0,
          "x1": 1, "y1": 1, "x2": 20, "y2": 20}],
        "annotated",
        {"source_type": "imported_yolo"},
    )
    assert imported["annotation_origin"] == "imported"

    ai_empty = app_module._annotation_summary_for_material_index(
        [],
        "confirmed_empty",
        {"annotation_origin": "ai_confirmed"},
    )
    assert ai_empty["annotation_origin"] == "ai_confirmed"

    explicit_ai = app_module._annotation_summary_for_material_index(
        [{"id": "ai", "label": "fire", "class_id": 0,
          "x1": 1, "y1": 1, "x2": 20, "y2": 20,
          "source": "ai_candidate_confirmed"}],
        "annotated",
        {"annotation_origin": "manual", "source_type": "imported_yolo"},
    )
    assert explicit_ai["annotation_origin"] == "ai_confirmed"

    assert "_annotation_summary_for_material_index" in inspect.getsource(
        app_module._v52_annotation_index_worker
    )
    assert "_annotation_summary_for_material_index" in inspect.getsource(
        app_module._v53_index_annotations_sync
    )



def test_manual_save_recovers_legacy_ai_origin_without_box_source(client, seeded_project):
    import app as app_module

    pid, image = seeded_project
    app_module.write_annotation(
        pid,
        image["id"],
        [{
            "id": "legacy-ai-box",
            "class_id": 0,
            "label": "fire",
            "x1": 10,
            "y1": 10,
            "x2": 50,
            "y2": 50,
        }],
        annotation_state="annotated",
        annotation_origin="ai_confirmed",
    )

    saved = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [
                {
                    "id": "legacy-ai-box",
                    "label": "fire",
                    "x1": 12,
                    "y1": 12,
                    "x2": 52,
                    "y2": 52,
                },
                {
                    "id": "new-manual-box",
                    "label": "fire",
                    "x1": 60,
                    "y1": 20,
                    "x2": 90,
                    "y2": 70,
                },
            ],
            **_save_fields(client, pid, image["id"]),
        },
    )

    assert saved.status_code == 200, saved.text
    body = saved.json()
    boxes = {box["id"]: box for box in body["annotation"]["boxes"]}
    assert boxes["legacy-ai-box"]["source"] == "ai_candidate_confirmed"
    assert boxes["new-manual-box"]["source"] == "manual"
    assert body["image"]["annotation_origin"] == "mixed"

    assert app_module._annotation_box_source_fallback({
        "annotation_origin": "manual",
        "source_type": "imported_yolo",
    }) == "manual"
    assert app_module._annotation_box_source_fallback({
        "source_type": "imported_coco",
    }) == "imported"


def test_manual_annotation_get_and_save_do_not_scan_full_material_library(client, seeded_project, monkeypatch):
    import app as app_module

    pid, image = seeded_project
    monkeypatch.setattr(
        app_module,
        "load_images",
        lambda *_args, **_kwargs: pytest.fail(
            "single-image annotation GET/save must use indexed material lookup"
        ),
    )

    loaded = client.get(f"/api/projects/{pid}/annotations/{image['id']}")
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["image"]["id"] == image["id"]

    saved = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={"boxes": [{"label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 90}], **_save_fields(client, pid, image["id"])},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["image"]["id"] == image["id"]
    assert saved.json()["image"]["box_count"] == 1
    readback = client.get(f"/api/projects/{pid}/annotations/{image['id']}")
    assert readback.status_code == 200, readback.text
    persisted = readback.json()["annotation"]
    assert persisted["version"] == loaded.json()["annotation"]["version"] + 1
    assert persisted["boxes"] == saved.json()["annotation"]["boxes"]
    assert persisted["annotation_state"] == "annotated"



def test_manual_save_returns_conflict_if_label_changes_before_gt_commit(
    client, seeded_project, monkeypatch,
):
    import app as app_module
    from platform_core.annotation_repository import AnnotationLabelStateError

    pid, image = seeded_project

    def reject_stale_label(*_args, **_kwargs):
        raise AnnotationLabelStateError(["fire"])

    monkeypatch.setattr(app_module, "write_annotation", reject_stale_label)
    response = client.post(
        f"/api/projects/{pid}/annotations/{image['id']}",
        json={
            "boxes": [
                {"label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 90}
            ],
            **_save_fields(client, pid, image["id"]),
        },
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "ANNOTATION_LABEL_STATE_CHANGED"


def test_rescan_content_change_requires_formal_re_review_before_training(client, seeded_project):
    import app as app_module
    from platform_core.snapshots import build_snapshot

    pid, image = seeded_project
    image_id = image["id"]
    path = f"/api/projects/{pid}/annotations/{image_id}"
    first = client.post(
        path,
        json={"boxes": [{"label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 90}], **_save_fields(client, pid, image_id)},
    )
    assert first.status_code == 200, first.text
    materials = app_module.material_store(pid)
    old = materials.get(image_id)
    assert old["annotation_source_content_sha256"] == old["content_sha256"]

    new_hash = "e" * 64 if old["content_sha256"] != "e" * 64 else "f" * 64
    materials.patch({image_id: {
        "content_sha256": new_hash,
        "annotation_needs_review": True,
        "annotation_review_reason": "SOURCE_CONTENT_CHANGED",
        "needs_review": True,
    }})
    formal = app_module.read_annotation(pid, image_id)
    before = materials.get(image_id)
    before["boxes"] = formal["boxes"]
    before["annotation_scope"] = formal["annotation_scope"]
    before["annotation_state"] = formal["annotation_state"]
    with pytest.raises(ValueError, match="需要重新审核"):
        build_snapshot([before], [image_id], [], [{"code": "fire"}], seed=11)

    # Reconfirmation is a deliberate user action; historical GT was not deleted.
    reviewed = client.post(
        path,
        json={"boxes": [{"label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 90}], **_save_fields(client, pid, image_id)},
    )
    assert reviewed.status_code == 200, reviewed.text
    after = materials.get(image_id)
    assert after["annotation_source_content_sha256"] == new_hash
    assert after["annotation_needs_review"] is False
    assert after["annotation_review_reason"] == ""
    assert after["needs_review"] is False
    updated = app_module.read_annotation(pid, image_id)
    after["boxes"] = updated["boxes"]
    after["annotation_scope"] = updated["annotation_scope"]
    after["annotation_state"] = updated["annotation_state"]
    accepted = build_snapshot([after], [image_id], [], [{"code": "fire"}], seed=11)
    assert accepted["images"][0]["annotation_state"] == "annotated"


def test_annotation_governance_migration_preserves_original_http_contract():
    import re
    import app as application
    try:
        from fastapi.routing import iter_route_contexts
        route_contexts = list(iter_route_contexts(application.app.routes))
    except ImportError:
        from types import SimpleNamespace
        route_contexts = [SimpleNamespace(path=route.path, original_route=route) for route in application.app.routes if hasattr(route, "path")]
    expected = [('post', '/api/projects/{project_id}/labels', 'add_label', 'AddLabelReq'), ('get', '/api/projects/{project_id}/annotations/{image_id}', 'get_annotation', None), ('post', '/api/projects/{project_id}/annotations/{image_id}', 'save_annotation', 'AnnotationSave'), ('put', '/api/v12/projects/{project_id}/labels/{class_id}', 'v12_update_label', 'LabelUpdateReq'), ('delete', '/api/v12/projects/{project_id}/labels/{class_id}', 'v12_delete_label', None), ('post', '/api/v52/projects/{project_id}/labels/remap', 'v52_remap_import_labels', 'V52LabelRemapReq'), ('get', '/api/v54/projects/{project_id}/label-schema', 'v54_label_schema', None), ('post', '/api/v54/projects/{project_id}/labels/unify/preview', 'v54_preview_unify_labels', 'V54LabelsUnifyPreviewReq'), ('post', '/api/v54/projects/{project_id}/labels/unify', 'v54_unify_labels', 'V54LabelsUnifyReq'), ('post', '/api/v54/projects/{project_id}/labels/{class_id}/unify', 'v54_unify_label', 'V54LabelUnifyReq')]
    schema = application.app.openapi()
    for method, path, name, payload in expected:
        operation = schema["paths"][path][method]
        assert operation["operationId"] == re.sub(r"\W", "_", name + path) + "_" + method
        routes = [context for context in route_contexts if context.path == path and method.upper() in getattr(context.original_route, "methods", set())]
        assert len(routes) == 1
        assert routes[0].original_route.endpoint.__module__ == "platform_core.annotation_governance_api"
        if payload:
            assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/" + payload
    annotation = schema["components"]["schemas"]["AnnotationSave"]["properties"]
    assert {"expected_version", "source_content_sha256", "reviewed_label_codes", "annotation_state"} <= set(annotation)
    assert "_review_actor" not in annotation and "_review_codes" not in annotation


def test_confirmed_ambiguity_drafts_are_exact_and_actor_bound(tmp_path):
    from fastapi import HTTPException
    from platform_core.ai_annotation_contracts import ConfirmedDraftSelection
    from platform_core.ai_annotation_service import AiAnnotationService
    from platform_core.annotation_candidates import CandidateStore
    from platform_core.task_runtime import ArtifactStore

    store = CandidateStore(ArtifactStore(tmp_path), task_id="ambiguity-proof")
    store.initialize(labels=["person"], total_images=2)
    store.append_items([
        {"image_id": image_id, "status": "success", "boxes": [], "source_content_sha256": "a" * 64}
        for image_id in ("selected", "automatic")
    ])
    store.save_draft("selected", [], expected_revision=0, request_id="manual-fixture", actor="reviewer")
    store.save_draft("automatic", [], expected_revision=0, request_id="automatic-fixture", actor="reviewer", automatic=True)
    expected = ConfirmedDraftSelection(image_id="selected", draft_revision=1, source_content_sha256="a" * 64)
    verify = AiAnnotationService._confirmed_draft_ids
    assert verify(store, "reviewer", [expected]) == ["selected"]
    with pytest.raises(HTTPException) as other_actor:
        verify(store, "other", [expected])
    assert other_actor.value.status_code == 409
    with pytest.raises(HTTPException) as automated:
        verify(store, "reviewer", [expected.model_copy(update={"image_id": "automatic"})])
    assert automated.value.status_code == 409
    with pytest.raises(HTTPException) as wrong_revision:
        verify(store, "reviewer", [expected.model_copy(update={"draft_revision": 2})])
    assert wrong_revision.value.status_code == 409
