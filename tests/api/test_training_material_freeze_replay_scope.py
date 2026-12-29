"""Small isolated backend verification for freeze member and receipt replay."""
from __future__ import annotations

from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.training_material_picker_api import training_material_picker_router


def _record(index: int) -> dict:
    image_id = f"m{index:04d}"
    return {
        "id": image_id,
        "filename": f"material-{index:04d}.jpg",
        "storage_source_id": "default_local",
        "storage_type": "local",
        "object_key": f"uploads/{image_id}.jpg",
        "content_sha256": f"{index + 1:064x}",
        "size_bytes": 1024 + index,
        "processing_status": "processed",
        "box_count": 1,
        "annotated": True,
        "labels": ["smoke"],
        "width": 400,
        "height": 200,
        "created_at": f"2026-09-15T12:00:{index:02d}+00:00",
    }


def test_freeze_and_derive_replay_preserve_members_exclusions_and_receipt(tmp_path):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    repository = MaterialRepository(project_path)
    repository.upsert_many([_record(index) for index in range(4)])
    annotations = AnnotationRepository(project_path)
    annotations.upsert_many([
        {
            "image_id": f"m{index:04d}",
            "annotation_state": "annotated",
            "boxes": [{
                "id": f"box-{index}",
                "label": "smoke",
                "class_id": 0,
                "x1": 20,
                "y1": 20,
                "x2": 200,
                "y2": 120,
            }],
        }
        for index in range(4)
    ])
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda _project, algorithm: {"id": algorithm},
    ))
    client = TestClient(app)
    endpoint = "/api/v62/projects/p1/training-materials"
    scope = {
        "algorithm_asset_id": "algorithm-a",
        "role": "train",
        "history_policy": "include_history",
        "model": "yolo11n.pt",
        "framework": "ultralytics",
        "base_version_id": "",
        "train_labels": [],
    }
    request_id = str(uuid4())
    parent = client.post(endpoint + "/selection-reference", json={**scope, "request_id": request_id})
    assert parent.status_code == 200, parent.text
    parent_receipt = parent.json()
    assert parent_receipt["count"] == 4
    replay_parent = client.post(endpoint + "/selection-reference", json={**scope, "request_id": request_id})
    assert replay_parent.status_code == 200, replay_parent.text
    assert replay_parent.json()["selection_ref"] == parent_receipt["selection_ref"]
    assert replay_parent.json()["count"] == 4
    members = client.post(endpoint + "/selection-membership", json={
        **scope, "selection_ref": parent_receipt["selection_ref"],
        "image_ids": ["m0000", "m0001", "m0002", "m0003"],
    })
    assert members.status_code == 200, members.text
    assert members.json()["items"] == ["m0000", "m0001", "m0002", "m0003"]

    revision = client.get(endpoint + "/revision", params={"algorithm_asset_id": "algorithm-a"}).json()
    derive_id = str(uuid4())
    derive_scope = {
        **scope,
        "parent_ref": parent_receipt["selection_ref"],
        "excluded_image_ids": ["m0001"],
        "expected_revisions": revision,
        "confirm": True,
        "request_id": derive_id,
    }
    derived = client.post(endpoint + "/selection-derive", json=derive_scope)
    assert derived.status_code == 200, derived.text
    child = derived.json()
    assert child["count"] == 3
    assert child["parent_ref"] == parent_receipt["selection_ref"]
    assert child["selection_ref"] != parent_receipt["selection_ref"]
    replay_derived = client.post(endpoint + "/selection-derive", json=derive_scope)
    assert replay_derived.status_code == 200, replay_derived.text
    assert replay_derived.json() == child
    child_members = client.post(endpoint + "/selection-membership", json={
        **scope, "selection_ref": child["selection_ref"],
        "image_ids": ["m0000", "m0001", "m0002", "m0003"],
    })
    assert child_members.json()["items"] == ["m0000", "m0002", "m0003"]
    summary = client.post(endpoint + "/selection-summary", json={
        **scope, "train_selection_ref": child["selection_ref"], "image_ids": [],
        "summary_only": True, "train_labels": [],
    })
    assert summary.status_code == 200, summary.text
    assert summary.json()["requested_count"] == 3
    assert summary.json()["matched_count"] == 3
    assert summary.json()["selection_reference"] is True

    changed_freeze = client.post(endpoint + "/selection-reference", json={
        **scope, "query": "other", "request_id": request_id,
    })
    assert changed_freeze.status_code == 422
    changed_derive = client.post(endpoint + "/selection-derive", json={
        **derive_scope, "excluded_image_ids": [],
    })
    assert changed_derive.status_code == 422
    parent_members = client.post(endpoint + "/selection-membership", json={
        **scope, "selection_ref": parent_receipt["selection_ref"],
        "image_ids": ["m0000", "m0001", "m0002", "m0003"],
    })
    assert parent_members.json()["items"] == ["m0000", "m0001", "m0002", "m0003"]
    child_members_again = client.post(endpoint + "/selection-membership", json={
        **scope, "selection_ref": child["selection_ref"],
        "image_ids": ["m0000", "m0001", "m0002", "m0003"],
    })
    assert child_members_again.json()["items"] == ["m0000", "m0002", "m0003"]
