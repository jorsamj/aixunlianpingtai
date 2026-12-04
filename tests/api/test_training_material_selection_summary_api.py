from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.training_material_picker_api import training_material_picker_router


def _record(index: int, *, annotated: bool = True) -> dict:
    image_id = f"s{index:05d}"
    labels = ["smoke"] if index % 2 == 0 else ["person"]
    if index % 5 == 0:
        labels.append("helmet")
    return {
        "id": image_id,
        "filename": f"summary-{index:05d}.jpg",
        "storage_source_id": "default_local",
        "storage_type": "local",
        "object_key": f"uploads/{image_id}.jpg",
        "content_sha256": f"{index + 1:064x}"[-64:],
        "size_bytes": 1000 + index,
        "processing_status": "processed",
        "box_count": 2 if annotated else 0,
        "annotated": annotated,
        "labels": labels if annotated else [],
        "created_at": f"2026-09-15T12:{(index // 60) % 60:02d}:{index % 60:02d}+00:00",
    }


def _client(tmp_path, algorithm_provider=None):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    repository = MaterialRepository(project_path)
    repository.upsert_many([_record(index, annotated=index < 1000) for index in range(1200)])

    annotations = AnnotationRepository(project_path)
    rows = []
    for index in range(1000):
        base_label = "smoke" if index % 2 == 0 else "person"
        labels = [base_label]
        second_label = "helmet" if index % 5 == 0 else base_label
        labels.append(second_label)
        rows.append({
            "image_id": f"s{index:05d}",
            "annotation_state": "annotated",
            "annotation_scope": sorted(set(labels)),
            "boxes": [
                {
                    "id": f"box-{index}-0",
                    "label": base_label,
                    "class_id": 0 if base_label == "smoke" else 1,
                    "x1": 10,
                    "y1": 10,
                    "x2": 30,
                    "y2": 30,
                },
                {
                    "id": f"box-{index}-1",
                    "label": second_label,
                    "class_id": (
                        2 if second_label == "helmet"
                        else (0 if second_label == "smoke" else 1)
                    ),
                    "x1": 40,
                    "y1": 40,
                    "x2": 60,
                    "y2": 60,
                },
            ],
        })
    for offset in range(0, len(rows), 500):
        annotations.upsert_many(
            rows[offset:offset + 500],
            project_material=False,
        )

    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=algorithm_provider,
    ))
    return TestClient(app)


def test_opt_in_selection_validation_checks_offpage_history_and_test_unknown(tmp_path):
    from platform_core.training_material_usage import TrainingMaterialUsage
    client = _client(tmp_path)
    repository = MaterialRepository(tmp_path/'data'/'projects'/'p1')
    path = tmp_path/'data'/'task_runtime'/'tasks.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    import sqlite3
    sqlite3.connect(path).close()
    usage = TrainingMaterialUsage(path)
    source = repository.get('s00000')
    usage.record_selected('p1','a','executed', {'snapshot_id':'snap','images':[{'image_id':'s00000','role':'train','content_sha256':source['content_sha256']}]}, source_images=[source])
    usage.record_execution('executed', completed_epoch=True)
    endpoint = '/api/v62/projects/p1/training-materials/selection-summary'
    payload = {'image_ids':['s00000','s00001'], 'algorithm_asset_id':'a','summary_only':True,'validate_selection':True}
    result = client.post(endpoint, json=payload)
    assert result.status_code == 200
    validation = result.json()['selection_validation']
    assert validation['requested_count'] == 2
    assert validation['eligible_count'] == 1
    assert validation['excluded_count'] == 1
    assert 'image_ids' not in validation
    included = client.post(endpoint, json={**payload,'history_policy':'include_history'}).json()['selection_validation']
    assert included['eligible_count'] == 2
    tested = client.post(endpoint, json={**payload,'role':'test','history_policy':'include_history'}).json()['selection_validation']
    assert tested['eligible_count'] == 0
    assert tested['unknown_count'] >= 1
    assert 'selection_validation' not in client.post(endpoint, json={'image_ids':['s00001'],'summary_only':True}).json()
    assert client.post(endpoint, json={**payload,'image_ids':[f'id{i}' for i in range(2001)]}).status_code == 422


def test_selection_summary_aggregates_selected_ids_without_returning_material_rows(tmp_path):
    client = _client(tmp_path)
    requested = [f"s{index:05d}" for index in range(1100)] + ["missing-material", "s00001"]
    response = client.post(
        "/api/v62/projects/p1/training-materials/selection-summary",
        json={"image_ids": requested},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["requested_count"] == 1101
    assert body["matched_count"] == 1100
    assert body["eligible_count"] == 1000
    assert body["eligible_total"] == 1000
    assert body["box_count"] == 2000
    assert body["label_counts"]["smoke"] == 500
    assert body["label_counts"]["person"] == 500
    assert body["label_counts"]["helmet"] == 200
    assert set(body["label_codes"]) == {"smoke", "person", "helmet"}
    assert "items" not in body


def test_summary_only_avoids_submitting_role_and_negative_plan(tmp_path):
    client = _client(tmp_path)
    response = client.post(
        "/api/v62/projects/p1/training-materials/selection-summary",
        json={"image_ids": ["s00001", "s00002"], "algorithm_asset_id": "does-not-exist",
              "base_version_id": "old-version", "summary_only": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["requested_count"] == 2
    assert "sample_role_counts" not in response.json()


def test_selection_summary_empty_selection_still_returns_available_training_total(tmp_path):
    client = _client(tmp_path)
    response = client.post(
        "/api/v62/projects/p1/training-materials/selection-summary",
        json={"image_ids": []},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["requested_count"] == 0
    assert body["eligible_count"] == 0
    assert body["eligible_total"] == 1000
    assert body["label_codes"] == []


def test_selection_summary_rejects_non_list_ids(tmp_path):
    client = _client(tmp_path)
    response = client.post(
        "/api/v62/projects/p1/training-materials/selection-summary",
        json={"image_ids": "s00001"},
    )
    assert response.status_code == 422


def test_selection_summary_validates_only_a_matching_frozen_test_reference(tmp_path):
    import sqlite3
    from uuid import uuid4

    from platform_core.training_selection_reference import read_selection, selection_context

    client = _client(tmp_path, lambda project_id, algorithm_id: {"id": algorithm_id, "project_id": project_id})
    runtime = tmp_path / "data" / "task_runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(runtime / "tasks.sqlite3").close()
    from platform_core.training_material_usage import TrainingMaterialUsage
    TrainingMaterialUsage(runtime / "tasks.sqlite3").mark_coverage("p1", "a", complete=True)
    endpoint = "/api/v62/projects/p1/training-materials"
    keys = ("repository_revision", "annotation_revision", "usage_revision",
            "negative_pool_revision", "negative_confirmation_revision")
    scope = {"algorithm_asset_id": "a", "role": "test", "query": "summary-0000"}
    parent = client.post(endpoint + "/selection-reference", json={**scope, "request_id": str(uuid4())})
    assert parent.status_code == 200, parent.text
    assert parent.json()["count"] == 10
    context = selection_context(tmp_path / "data", "p1", scope, "test")
    child = client.post(endpoint + "/selection-derive", json={
        **scope, "parent_ref": parent.json()["selection_ref"], "excluded_image_ids": ["s00001"],
        "expected_revisions": dict(zip(keys, context["revisions"])), "confirm": True,
        "request_id": str(uuid4()),
    })
    assert child.status_code == 200, child.text
    assert len(read_selection(tmp_path / "data", child.json()["selection_ref"], context)) == 9

    summary = client.post(endpoint + "/selection-summary", json={
        "algorithm_asset_id": "a", "role": "test", "summary_only": True,
        "test_selection_ref": child.json()["selection_ref"],
    })
    assert summary.status_code == 200, summary.text
    assert summary.json()["requested_count"] == summary.json()["matched_count"] == 9
    assert summary.json()["selection_reference"] is True

    mixed = client.post(endpoint + "/selection-summary", json={
        "algorithm_asset_id": "a", "role": "test",
        "test_selection_ref": child.json()["selection_ref"],
        "train_selection_ref": parent.json()["selection_ref"],
    })
    assert mixed.status_code == 422
    wrong_role = client.post(endpoint + "/selection-summary", json={
        "algorithm_asset_id": "a", "test_selection_ref": child.json()["selection_ref"],
    })
    assert wrong_role.status_code == 422

    # A frozen Test range is gated by formal ground truth; Train keeps its scope.
    unannotated = {"algorithm_asset_id": "a", "query": "summary-01"}
    assert client.post(endpoint + "/selection-reference", json={
        **unannotated, "role": "test", "request_id": str(uuid4()),
    }).status_code == 422
    train = client.post(endpoint + "/selection-reference", json={
        **unannotated, "role": "train", "request_id": str(uuid4()),
    })
    assert train.status_code == 200, train.text
    assert train.json()["count"] == 200



def test_training_material_picker_supports_authoritative_random_page(tmp_path):
    client = _client(tmp_path)
    response = client.get(
        "/api/v62/projects/p1/training-materials?page=3&page_size=20"
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [row["id"] for row in body["items"]] == [
        f"s{index:05d}" for index in range(40, 60)
    ]
    assert body["page"] == 3
    assert body["page_size"] == 20
    assert body["total"] == 1200
    assert body["total_pages"] == 60
    assert body["has_previous"] is True
    assert body["has_next"] is True


def test_training_material_picker_keeps_cursor_contract_and_rejects_overflow_page(
    tmp_path,
):
    client = _client(tmp_path)
    first = client.get("/api/v62/projects/p1/training-materials?limit=20")
    assert first.status_code == 200, first.text
    assert first.json()["next_cursor"]
    second = client.get(
        "/api/v62/projects/p1/training-materials",
        params={"limit": 20, "cursor": first.json()["next_cursor"]},
    )
    assert second.status_code == 200, second.text
    assert second.json()["items"][0]["id"] == "s00020"

    overflow = client.get(
        "/api/v62/projects/p1/training-materials?page=99999&page_size=20"
    )
    assert overflow.status_code == 422
    assert "page" in overflow.json()["detail"]


def _compatibility_client(tmp_path):
    data_dir = tmp_path / "data"
    project_path = data_dir / "projects" / "p1"
    project_path.mkdir(parents=True)
    (project_path / "meta.json").write_text(
        json.dumps({
            "label_meta": [
                {"code": "helmet", "class_id": 0, "active": True},
                {"code": "person", "class_id": 1, "active": True},
            ],
        }),
        encoding="utf-8",
    )
    materials = MaterialRepository(project_path)
    materials.upsert_many([
        {
            **_record(1),
            "id": "partial",
            "filename": "partial.jpg",
            "labels": ["helmet"],
            "dataset_id": "default",
        },
        {
            **_record(2),
            "id": "complete",
            "filename": "complete.jpg",
            "labels": ["person"],
            "dataset_id": "default",
        },
    ])
    annotations = AnnotationRepository(project_path)
    annotations.upsert(
        "partial",
        [{"label": "helmet", "class_id": 0, "x1": 1, "y1": 1, "x2": 10, "y2": 10}],
        annotation_state="annotated",
        annotation_scope=["helmet"],
        project_material=False,
    )
    annotations.upsert(
        "complete",
        [{"label": "person", "class_id": 1, "x1": 1, "y1": 1, "x2": 10, "y2": 10}],
        annotation_state="annotated",
        annotation_scope=["helmet", "person"],
        project_material=False,
    )
    algorithm = {"id": "alg-1", "versions": []}
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        algorithm_provider=lambda project_id, algorithm_id: (
            algorithm if project_id == "p1" and algorithm_id == "alg-1" else None
        ),
    ))
    return TestClient(app)


def test_training_compatibility_lists_all_missing_labels(tmp_path):
    client = _compatibility_client(tmp_path)

    response = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={
            "algorithm_asset_id": "alg-1",
            "image_ids": ["partial", "complete"],
            "train_labels": ["helmet", "person"],
            "model": "yolo11n.pt",
            "framework": "ultralytics",
            "split_mode": "random_test_from_training_pool",
            "experiment_percent": 20,
            "validation_percent": 20,
            "limit": 50,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["issue_count"] == 1
    assert body["effective_label_codes"] == ["helmet", "person"]
    assert body["items"][0]["image_id"] == "partial"
    assert body["items"][0]["missing_label_codes"] == ["person"]
    assert body["items"][0]["filename"] == "partial.jpg"
    assert body["items"][0]["thumbnail_url"].endswith(
        "/training-materials/partial/thumbnail?size=192"
    )


def test_training_compatibility_accepts_final_training_submit_payload(tmp_path):
    client = _compatibility_client(tmp_path)

    response = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={
            "algorithm_asset_id": "alg-1",
            "train_image_ids": ["partial", "complete"],
            "test_image_ids": [],
            "train_labels": ["helmet", "person"],
            "model": "yolo11n.pt",
            "framework": "ultralytics",
            "split_mode": "random_test_from_training_pool",
            "experiment_percent": 20,
            "validation_percent": 20,
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["issue_count"] == 1
    assert response.json()["items"][0]["image_id"] == "partial"


def test_training_compatibility_rejects_unknown_algorithm(tmp_path):
    client = _compatibility_client(tmp_path)

    response = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={
            "algorithm_asset_id": "missing",
            "image_ids": ["partial"],
            "train_labels": ["helmet"],
        },
    )

    assert response.status_code == 404


def test_training_compatibility_passes_after_explicit_partial_review(tmp_path):
    client = _compatibility_client(tmp_path)
    project_path = tmp_path / "data" / "projects" / "p1"
    annotations = AnnotationRepository(project_path)
    current = annotations.get("partial")
    saved = annotations.upsert(
        "partial",
        current["boxes"],
        annotation_state="annotated",
        annotation_scope=["helmet", "person"],
        expected_version=current["version"],
        project_material=False,
    )
    assert saved["annotation_scope"] == ["helmet", "person"]

    response = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={
            "algorithm_asset_id": "alg-1",
            "image_ids": ["partial", "complete"],
            "train_labels": ["helmet", "person"],
            "model": "yolo11n.pt",
            "framework": "ultralytics",
            "split_mode": "random_test_from_training_pool",
            "experiment_percent": 20,
            "validation_percent": 20,
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["compatible"] is True
    assert response.json()["issue_count"] == 0


def test_training_compatibility_pages_reuse_revision_keyed_evaluation(
    tmp_path,
    monkeypatch,
):
    client = _compatibility_client(tmp_path)
    project_path = tmp_path / "data" / "projects" / "p1"
    materials = MaterialRepository(project_path)
    annotations = AnnotationRepository(project_path)
    materials.upsert_many([{
        **_record(3),
        "id": "partial-two",
        "filename": "partial-two.jpg",
        "labels": ["helmet"],
        "dataset_id": "default",
    }])
    annotations.upsert(
        "partial-two",
        [{
            "label": "helmet",
            "class_id": 0,
            "x1": 1,
            "y1": 1,
            "x2": 10,
            "y2": 10,
        }],
        annotation_state="annotated",
        annotation_scope=["helmet"],
        project_material=False,
    )

    material_reads = 0
    annotation_reads = 0
    original_material_get_many = MaterialRepository.get_many
    original_annotation_get_many = AnnotationRepository.get_many

    def counted_material_get_many(self, image_ids):
        nonlocal material_reads
        material_reads += 1
        return original_material_get_many(self, image_ids)

    def counted_annotation_get_many(self, image_ids):
        nonlocal annotation_reads
        annotation_reads += 1
        return original_annotation_get_many(self, image_ids)

    monkeypatch.setattr(MaterialRepository, "get_many", counted_material_get_many)
    monkeypatch.setattr(AnnotationRepository, "get_many", counted_annotation_get_many)
    payload = {
        "algorithm_asset_id": "alg-1",
        "image_ids": ["partial", "partial-two", "complete"],
        "train_labels": ["helmet", "person"],
        "model": "yolo11n.pt",
        "framework": "ultralytics",
        "split_mode": "random_test_from_training_pool",
        "experiment_percent": 20,
        "validation_percent": 20,
        "page_size": 1,
    }

    first = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={**payload, "page": 1},
    )
    assert first.status_code == 200, first.text
    assert first.json()["page"] == 1
    assert first.json()["page_size"] == 1
    assert first.json()["total"] == 2
    assert first.json()["total_pages"] == 2
    assert first.json()["has_previous"] is False
    assert first.json()["has_next"] is True
    first_read_counts = material_reads, annotation_reads
    assert first_read_counts[0] > 0
    assert first_read_counts[1] > 0

    second = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={**payload, "page": 2},
    )
    assert second.status_code == 200, second.text
    assert second.json()["page"] == 2
    assert second.json()["items"][0]["image_id"] == "partial-two"
    assert (material_reads, annotation_reads) == first_read_counts

    current = annotations.get("partial-two")
    annotations.upsert(
        "partial-two",
        current["boxes"],
        annotation_state="annotated",
        annotation_scope=["helmet", "person"],
        expected_version=current["version"],
        project_material=False,
    )
    refreshed = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={**payload, "page": 1},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["total"] == 1
    assert (material_reads, annotation_reads) > first_read_counts


def test_training_compatibility_rejects_page_outside_filtered_result(tmp_path):
    client = _compatibility_client(tmp_path)
    response = client.post(
        "/api/v62/projects/p1/training-materials/compatibility",
        json={
            "algorithm_asset_id": "alg-1",
            "image_ids": ["partial", "complete"],
            "train_labels": ["helmet", "person"],
            "model": "yolo11n.pt",
            "framework": "ultralytics",
            "page": 99999,
            "page_size": 10,
        },
    )
    assert response.status_code == 422
    assert "page" in response.json()["detail"]


def test_training_compatibility_resolves_current_scope_issues_without_integrity_audit(tmp_path):
    client=_compatibility_client(tmp_path)
    project=tmp_path/'data'/'projects'/'p1'
    payload={'algorithm_asset_id':'alg-1','image_ids':['partial','complete'],'train_labels':['helmet','person'],
        'model':'yolo11n.pt','framework':'ultralytics','selection_action':'RESOLVE_SELECTION',
        'expected_material_revision':MaterialRepository(project).current_revision(),
        'expected_annotation_revision':AnnotationRepository(project).current_revision(),
        'selection':{'all_issues':True,'query':'does-not-match','issue_type':'other'}}
    response=client.post('/api/v62/projects/p1/training-materials/compatibility',json=payload)
    assert response.status_code==200,response.text
    assert response.json()['matching_image_ids']==['partial']
    assert response.json()['summary']['affected_image_count']==1
    payload['selection']={'image_ids':['complete']}
    rejected=client.post('/api/v62/projects/p1/training-materials/compatibility',json=payload)
    assert rejected.status_code==409,rejected.text
