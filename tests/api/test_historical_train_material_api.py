"""Inherited-version Train reuse is sourced from the frozen Snapshot only."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import MaterialRepository
from platform_core.negative_pool import NegativePool
from platform_core.task_runtime import ArtifactStore
from platform_core.training_material_picker_api import training_material_picker_router

SNAPSHOT_ID = "c" * 64


def _digest(index: int) -> str:
    return f"{index + 501:064x}"[-64:]


def _fixture(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "p1"
    repository = MaterialRepository(project)
    ids = ["hist-ok", "hist-changed", "hist-pool", "hist-test", "hist-negative"]
    rows = [{
        "id": image_id, "filename": f"{image_id}.png",
        "storage_source_id": "default_local", "storage_type": "local",
        "object_key": f"uploads/{image_id}.png", "size_bytes": 900 + index,
        "processing_status": "processed", "created_at": f"2026-10-0{index + 1}T00:00:00+00:00",
        "content_sha256": _digest(index),
    } for index, image_id in enumerate(ids)]
    repository.upsert_many(rows)
    (project / "meta.json").write_text(json.dumps({
        "labels": ["smoke", "person"],
        "label_meta": [{"code": "smoke", "status": "active"},
                       {"code": "person", "status": "active"}],
    }), encoding="utf-8")
    annotations = AnnotationRepository(project)
    annotations.upsert_many([
        {"image_id": "hist-ok", "annotation_state": "annotated",
         "annotation_scope": ["smoke"], "boxes": [{"id": "b1", "label": "smoke",
                                                    "x1": 1, "y1": 1, "x2": 20, "y2": 20}]},
        {"image_id": "hist-changed", "annotation_state": "annotated",
         "annotation_scope": ["smoke"], "boxes": [{"id": "b2", "label": "smoke",
                                                   "x1": 2, "y1": 2, "x2": 22, "y2": 22}]},
        {"image_id": "hist-test", "annotation_state": "annotated",
         "annotation_scope": ["smoke"], "boxes": [{"id": "b3", "label": "smoke",
                                                   "x1": 3, "y1": 3, "x2": 23, "y2": 23}]},
        {"image_id": "hist-negative", "annotation_state": "annotated",
         "annotation_scope": ["person", "smoke"], "boxes": [{"id": "b4", "label": "person",
                                                             "x1": 4, "y1": 4, "x2": 24, "y2": 24}]},
    ])
    NegativePool(repository).members(["hist-pool"])
    snapshots = project / "snapshots"
    snapshots.mkdir(parents=True)
    (snapshots / ("d" * 64 + ".json")).write_text(
        json.dumps({"test_image_ids": ["hist-test"]}), encoding="utf-8")
    task_id = "task-historical"
    artifacts = ArtifactStore(data_dir / "task_runtime" / "artifacts")
    artifacts.atomic_write_json(task_id, "snapshot.json", {
        "snapshot_id": SNAPSHOT_ID,
        "ids": {"train": ["hist-ok", "hist-changed", "hist-pool", "hist-test", "hist-negative"],
                "validation": [], "test": []},
        "label_schema": [{"code": "smoke", "class_id": 0}],
        "images": [
            {"id": "hist-ok", "content_sha256": _digest(0)},
            {"id": "hist-changed", "content_sha256": "f" * 64},
            {"id": "hist-pool", "content_sha256": _digest(2)},
            {"id": "hist-test", "content_sha256": _digest(3)},
            {"id": "hist-negative", "content_sha256": _digest(4)},
        ],
    })
    algorithm = {"id": "a1", "name": "Fire", "versions": [{
        "id": "v1", "snapshot_id": SNAPSHOT_ID,
        "training_lineage": {"task_id": task_id, "snapshot_id": SNAPSHOT_ID},
    }]}
    app = FastAPI()
    app.include_router(training_material_picker_router(
        lambda project_id: {"id": project_id} if project_id == "p1" else None,
        lambda: data_dir,
        project_path_provider=lambda _: project,
        algorithm_provider=lambda _project, algorithm_id: algorithm if algorithm_id == "a1" else None,
    ))
    return TestClient(app), repository, annotations, algorithm


def test_snapshot_train_members_are_rechecked_before_reuse(tmp_path):
    client, repository, annotations, _ = _fixture(tmp_path)
    endpoint = "/api/v62/projects/p1/training-materials/historical-train"
    before = {image_id: annotations.get(image_id) for image_id in ("hist-ok", "hist-changed")}
    response = client.get(endpoint, params={
        "algorithm_asset_id": "a1", "version_id": "v1", "page_size": 10,
        "train_labels": "smoke",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert body["snapshot_id"] == SNAPSHOT_ID
    assert body["total"] == 5
    rows = {row["id"]: row for row in body["items"]}
    assert rows["hist-ok"]["reusable"] is True
    assert rows["hist-ok"]["snapshot_content_sha256"] == rows["hist-ok"]["content_sha256"]
    assert rows["hist-changed"]["reusable"] is False
    assert "内容已变化" in " ".join(rows["hist-changed"]["reasons"])
    assert rows["hist-pool"]["reusable"] is False
    assert "负样本池" in " ".join(rows["hist-pool"]["reasons"])
    assert rows["hist-test"]["reusable"] is False
    assert "Test" in " ".join(rows["hist-test"]["reasons"])
    assert rows["hist-negative"]["reusable"] is False
    assert "正样本" in " ".join(rows["hist-negative"]["reasons"])
    assert body["eligible_on_page"] == 1
    # The endpoint is read-only for formal GT and materials.
    assert {image_id: annotations.get(image_id) for image_id in before} == before
    assert repository.get("hist-changed")["content_sha256"] == _digest(1)


def test_missing_snapshot_returns_explicit_empty_state(tmp_path):
    client, _, _, algorithm = _fixture(tmp_path)
    algorithm["versions"].append({"id": "v-no-snapshot", "training_lineage": {}})
    endpoint = "/api/v62/projects/p1/training-materials/historical-train"
    response = client.get(endpoint, params={
        "algorithm_asset_id": "a1", "version_id": "v-no-snapshot",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["items"] == [] and body["total"] == 0
    assert "暂无可信的历史训练 Snapshot" in body["message"]


def test_snapshot_without_its_own_identity_is_never_reused(tmp_path):
    """An artifact that cannot prove the inherited Snapshot identity is refused.

    The platform writer always stores ``snapshot_id`` inside ``snapshot.json``;
    an artifact missing it cannot be tied to the version's declared Snapshot, so
    it must not contribute historical Train members.
    """
    client, _, _, _ = _fixture(tmp_path)
    artifacts = ArtifactStore(tmp_path / "data" / "task_runtime" / "artifacts")
    artifacts.atomic_write_json("task-historical", "snapshot.json", {
        "ids": {"train": ["hist-ok"], "validation": [], "test": []},
        "label_schema": [{"code": "smoke", "class_id": 0}],
        "images": [{"id": "hist-ok", "content_sha256": _digest(0)}],
    })
    endpoint = "/api/v62/projects/p1/training-materials/historical-train"
    response = client.get(endpoint, params={
        "algorithm_asset_id": "a1", "version_id": "v1", "train_labels": "smoke",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["items"] == [] and body["total"] == 0
    assert "暂无可信的历史训练 Snapshot" in body["message"]


def test_unreadable_usage_evidence_never_reports_a_row_as_reusable(tmp_path, monkeypatch):
    """Formal Test protection lives in the usage owner too.

    If that projection cannot be read, "no protected material" is not proven, so
    every row must stay unreusable instead of silently passing the Test gate.
    """
    client, _, _, _ = _fixture(tmp_path)
    from platform_core.training_material_usage import TrainingMaterialUsage

    def unreadable(self, *args, **kwargs):
        raise OSError("usage owner unavailable")

    monkeypatch.setattr(TrainingMaterialUsage, "query_filter", unreadable)
    endpoint = "/api/v62/projects/p1/training-materials/historical-train"
    response = client.get(endpoint, params={
        "algorithm_asset_id": "a1", "version_id": "v1", "page_size": 10,
        "train_labels": "smoke",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["usage_evidence"] == "unavailable"
    assert body["eligible_on_page"] == 0
    assert body["items"] and all(row["reusable"] is False for row in body["items"])
    assert all("使用证据暂不可读取" in " ".join(row["reasons"]) for row in body["items"])


def test_pagination_slices_the_frozen_train_order(tmp_path):
    client, _, _, _ = _fixture(tmp_path)
    endpoint = "/api/v62/projects/p1/training-materials/historical-train"
    first = client.get(endpoint, params={
        "algorithm_asset_id": "a1", "version_id": "v1", "page": 1, "page_size": 2,
        "train_labels": "smoke",
    }).json()
    second = client.get(endpoint, params={
        "algorithm_asset_id": "a1", "version_id": "v1", "page": 3, "page_size": 2,
        "train_labels": "smoke",
    }).json()
    assert [row["id"] for row in first["items"]] == ["hist-ok", "hist-changed"]
    assert [row["id"] for row in second["items"]] == ["hist-negative"]
