import hashlib
import io
import uuid
from pathlib import Path

import pytest
from PIL import Image

import app as app_module
from platform_core.model_artifacts import ModelArtifactConfigPayload, ModelArtifactRepository
from platform_core.service_nodes import ServiceNodeRepository
import platform_core.cleaning_batches as cleaning_batches
from platform_core.cleaning import image_metrics
from platform_core.cleaning_analysis_runtime import CleaningAnalysisTimeout
from platform_core.task_runtime import (
    ArtifactStore, FencedTaskRepository, Scheduler, TaskKind, TaskStatus,
)
from platform_core.worker_registry import build_worker_registration


def test_clean_selection_spec_uses_label_or_and_annotation_state_intersection():
    selection, scope = app_module._v47_clean_selection_spec(
        "annotated", [],
        selection_spec={
            "scope": "FILTERED",
            "filters": {"labels": ["fire", "smoke"], "annotation_state": "annotated"},
        },
    )
    assert scope == "labels"
    assert selection == {
        "scope": "FILTERED",
        "filters": {"query": "", "storage_source_ids": [], "processing_status": None,
                    "split": None, "labels": ["fire", "smoke"], "annotated": None,
                    "annotation_state": "annotated"},
        "image_ids": [], "repository_revision": None,
    }


def test_clean_selection_mode_rejects_disguised_or_empty_ranges():
    with pytest.raises(ValueError, match="至少需要一个有效标签"):
        app_module._v47_clean_selection_spec(
            "all", [],
            selection_spec={"scope": "FILTERED", "filters": {}},
            selection_mode="labels",
        )
    with pytest.raises(ValueError, match="不能伪装"):
        app_module._v47_clean_selection_spec(
            "all", [],
            selection_spec={"scope": "SELECTED", "image_ids": ["material-1"]},
            selection_mode="all",
        )


def _png_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (400, 300), "gray").save(output, format="PNG")
    return output.getvalue()


def _create_project(client, name: str) -> str:
    response = client.post("/api/projects", json={"name": name, "labels": ["target"]})
    response.raise_for_status()
    return response.json()["id"]


def _upload(client, project_id: str, *names: str) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", (name, _png_bytes(), "image/png")) for name in names],
        data={"dataset_id": "default"},
    )
    response.raise_for_status()
    return response.json()


def _assert_durable_clean_task(project_id: str, task_id: str, expected_ids: list[str]):
    repository = app_module.shared_task_repository()
    task = repository.get(task_id)
    assert task is not None, "cleaning execution must be published to TaskRepository"
    assert task.project_id == project_id
    assert task.kind is TaskKind.MATERIAL_BATCH
    assert task.status is TaskStatus.QUEUED
    assert task.resource_key == f"materials:{project_id}"
    request = app_module.shared_task_artifacts().read_json(task_id, task.payload_ref, default={})
    assert request["operation"] == "CLEAN"
    assert sorted(request["selection_spec"]["image_ids"]) == sorted(expected_ids)


def _materials_scheduler(project_id: str):
    runtime = app_module.DATA_DIR / "task_runtime"
    repository = FencedTaskRepository(runtime / "tasks.sqlite3")
    artifacts = ArtifactStore(runtime / "artifacts")
    handlers, capabilities = build_worker_registration(app_module.DATA_DIR, {"materials"})
    scheduler = Scheduler(
        repository,
        artifacts,
        f"clean-contract-{project_id}-{uuid.uuid4().hex[:8]}",
        handlers,
        capabilities,
        lease_seconds=5,
        poll_seconds=0.01,
    )
    return scheduler, repository, artifacts


def test_v47_manual_clean_creation_publishes_material_batch_truth(client):
    project_id = _create_project(client, "manual-clean-unified-truth")
    uploaded = _upload(client, project_id, "manual-clean.png")
    image_id = uploaded["uploaded"][0]["id"]

    response = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"image_ids": [image_id], "task_name": "manual durable clean"},
    )
    response.raise_for_status()
    body = response.json()
    task_id = body["id"]
    assert "resource_queue_position" in body
    assert "resource_wait_reason" in body
    queue_position = body["resource_queue_position"]
    if queue_position is not None:
        assert isinstance(queue_position, int)
        assert queue_position >= 1
    wait_reason = body["resource_wait_reason"]
    if wait_reason is not None:
        assert isinstance(wait_reason, str)

    _assert_durable_clean_task(project_id, task_id, [image_id])


def test_clean_scope_filters_use_formal_annotation_state_not_box_count(client):
    project_id = _create_project(client, "clean-scope-formal-state")
    uploaded = _upload(
        client, project_id,
        "annotated.png", "unannotated.png", "confirmed-empty.png",
    )
    annotated_id, unannotated_id, empty_id = [
        item["id"] for item in uploaded["uploaded"]
    ]
    app_module.write_annotation(
        project_id,
        annotated_id,
        [{"class_id": 0, "label": "target", "x1": 5, "y1": 5, "x2": 80, "y2": 80}],
        annotation_state="annotated",
        annotation_origin="manual",
    )
    app_module.write_annotation(
        project_id, empty_id, [],
        annotation_state="confirmed_empty",
        annotation_origin="manual",
    )
    # Deliberately make box_count/annotated inconsistent. The explicit
    # annotation_state remains authoritative for cleaning scope selection.
    app_module.material_store(project_id).patch({
        unannotated_id: {"box_count": 99, "annotated": True},
    })

    expected = {
        "annotated": [annotated_id],
        "unannotated": [unannotated_id],
        "confirmed_empty": [empty_id],
    }
    for scope, expected_ids in expected.items():
        payload = app_module.V47CleanReq(
            clean_scope=scope,
            task_name=f"scope-{scope}",
        )
        batch_payload = app_module._v47_material_batch_payload(project_id, payload)
        assert batch_payload["selection_spec"]["scope"] == "FILTERED"
        assert batch_payload["selection_spec"]["filters"]["annotation_state"] == scope
        task_id = f"scope_{scope}_{uuid.uuid4().hex[:8]}"
        app_module.prepare_material_batch(
            project_id,
            app_module.material_store(project_id),
            app_module.shared_task_artifacts(),
            batch_payload,
            task_id=task_id,
        )
        assert sorted(app_module._v47_frozen_clean_selection_ids(task_id)) == sorted(expected_ids)


def test_clean_label_scope_freezes_or_matches_with_annotation_state_intersection(client):
    response = client.post(
        "/api/projects",
        json={"name": "clean-label-or-scope", "labels": ["fire", "smoke", "person"]},
    )
    response.raise_for_status()
    project_id = response.json()["id"]
    uploaded = _upload(client, project_id, "fire.png", "smoke.png", "person.png", "raw.png")
    fire_id, smoke_id, person_id, raw_id = [item["id"] for item in uploaded["uploaded"]]
    for image_id, class_id, label in (
        (fire_id, 0, "fire"), (smoke_id, 1, "smoke"), (person_id, 2, "person"),
    ):
        app_module.write_annotation(
            project_id, image_id,
            [{"class_id": class_id, "label": label, "x1": 5, "y1": 5, "x2": 80, "y2": 80}],
            annotation_state="annotated", annotation_origin="manual",
        )

    payload = app_module.V47CleanReq(
        clean_scope="annotated",
        selection_mode="labels",
        selection_spec={
            "scope": "FILTERED",
            "filters": {"labels": ["fire", "smoke"], "annotation_state": "annotated"},
        },
        task_name="labels-or-annotated",
    )
    batch_payload = app_module._v47_material_batch_payload(project_id, payload)
    assert batch_payload["selection_spec"]["filters"]["labels"] == ["fire", "smoke"]
    task_id = f"labels_or_{uuid.uuid4().hex[:8]}"
    app_module.prepare_material_batch(
        project_id, app_module.material_store(project_id),
        app_module.shared_task_artifacts(), batch_payload, task_id=task_id,
    )
    frozen = sorted(app_module._v47_frozen_clean_selection_ids(task_id))
    assert frozen == sorted([fire_id, smoke_id])
    assert person_id not in frozen and raw_id not in frozen


def test_clean_label_scope_rejects_unknown_or_inactive_formal_labels(client):
    project_id = _create_project(client, "clean-label-validity")
    payload = app_module.V47CleanReq(
        clean_scope="all",
        selection_mode="labels",
        selection_spec={
            "scope": "FILTERED",
            "filters": {"labels": ["retired-label"]},
        },
    )
    with pytest.raises(ValueError, match="当前有效正式标签"):
        app_module._v47_material_batch_payload(project_id, payload)


def test_selected_clean_scope_applies_secondary_state_inside_explicit_ids(client):
    project_id = _create_project(client, "clean-selected-state-intersection")
    uploaded = _upload(client, project_id, "marked.png", "raw.png")
    marked_id, raw_id = [item["id"] for item in uploaded["uploaded"]]
    app_module.write_annotation(
        project_id, marked_id,
        [{"class_id": 0, "label": "target", "x1": 5, "y1": 5, "x2": 80, "y2": 80}],
        annotation_state="annotated", annotation_origin="manual",
    )
    payload = app_module.V47CleanReq(
        clean_scope="unannotated",
        selection_spec={
            "scope": "SELECTED", "image_ids": [marked_id, raw_id],
            "filters": {"annotation_state": "unannotated"},
        },
    )
    batch_payload = app_module._v47_material_batch_payload(project_id, payload)
    task_id = f"selected_state_{uuid.uuid4().hex[:8]}"
    app_module.prepare_material_batch(
        project_id, app_module.material_store(project_id),
        app_module.shared_task_artifacts(), batch_payload, task_id=task_id,
    )
    assert app_module._v47_frozen_clean_selection_ids(task_id) == [raw_id]


def test_filtered_clean_confirmation_stays_inside_frozen_selection_and_exposes_provenance(client):
    project_id = _create_project(client, "clean-confirm-frozen-scope")
    uploaded = _upload(client, project_id, "annotated-only.png", "outside-unannotated.png")
    annotated_id, outside_id = [item["id"] for item in uploaded["uploaded"]]
    app_module.write_annotation(
        project_id,
        annotated_id,
        [{"class_id": 0, "label": "target", "x1": 10, "y1": 10, "x2": 120, "y2": 120}],
        annotation_state="annotated",
        annotation_origin="manual",
    )

    response = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"clean_scope": "annotated", "task_name": "annotated-only-clean"},
    )
    response.raise_for_status()
    task_id = response.json()["id"]
    assert app_module._v47_frozen_clean_selection_ids(task_id) == [annotated_id]

    scheduler, _repository, _artifacts = _materials_scheduler(project_id)
    for _ in range(10):
        current = app_module.shared_task_repository().get(task_id)
        assert current is not None
        if current.status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.PARTIAL_SUCCESS}:
            break
        assert scheduler.run_once() is True
    current = app_module.shared_task_repository().get(task_id)
    assert current is not None
    assert current.status is TaskStatus.SUCCEEDED, current.error

    result = client.get(
        f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/result"
    )
    result.raise_for_status()
    item = result.json()["result"]["items"][0]
    assert item["image_id"] == annotated_id
    assert item["annotation_state"] == "annotated"
    assert item["annotation_provenance"] == "manual"
    assert item["url"].endswith(f"/materials/{annotated_id}/content")
    audit = result.json()["result"]["annotation_audit"]
    assert audit["enabled"] is True
    assert audit["audited_images"] == 1
    assert audit["state_counts"]["annotated"] == 1
    assert audit["review_images"] == 0

    audit_page = client.get(
        f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/annotation-audit"
    )
    audit_page.raise_for_status()
    assert audit_page.json()["audited_images"] == 1
    assert audit_page.json()["items"] == []

    confirmed = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/confirm",
        json={"delete_ids": []},
    )
    confirmed.raise_for_status()
    assert confirmed.json()["processed_ids"] == [annotated_id]
    assert app_module.material_store(project_id).get(annotated_id)["clean_task_id"] == task_id
    assert not app_module.material_store(project_id).get(outside_id).get("clean_task_id")



def test_clean_agent_preflight_rejects_local_material_and_create_does_not_fallback(client):
    project_id = _create_project(client, "clean-agent-local-rejected")
    uploaded = _upload(client, project_id, "local-only.png")
    image_id = uploaded["uploaded"][0]["id"]

    preflight = client.post(
        f"/api/v47/projects/{project_id}/clean-runtime/preflight",
        json={"image_ids": [image_id]},
    )
    preflight.raise_for_status()
    truth = preflight.json()
    assert truth["local_available"] is True
    assert truth["default_execution_mode"] == "local"
    assert truth["agent_available"] is False
    assert truth["selected_count"] == 1
    assert truth["reason"]

    rejected = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={
            "image_ids": [image_id],
            "task_name": "must not fall back local",
            "execution_mode": "agent",
        },
    )
    assert rejected.status_code == 409
    assert not app_module.shared_task_repository().list(
        project_id=project_id,
        kinds={TaskKind.MATERIAL_BATCH},
        limit=20,
    ).items


def test_v47_agent_clean_publishes_agent_remote_capability_when_portable(client):
    project_id = _create_project(client, "clean-agent-portable")
    uploaded = _upload(client, project_id, "portable.png", "excluded-local.png")
    image_id = uploaded["uploaded"][0]["id"]
    excluded_id = uploaded["uploaded"][1]["id"]
    payload_bytes = _png_bytes()
    digest = hashlib.sha256(payload_bytes).hexdigest()

    source_id = f"clean-s3-{uuid.uuid4().hex[:8]}"
    app_module.storage_source_repository().create({
        "id": source_id,
        "name": "cleaning test object storage",
        "type": "s3",
        "config": {"bucket": "test-bucket"},
        "enabled": True,
    })
    materials = app_module.material_store(project_id)
    row = materials.get(image_id)
    assert row is not None
    row.update({
        "storage_source_id": source_id,
        "storage_type": "s3",
        "object_key": f"clean/{image_id}.png",
        "content_sha256": digest,
        "size_bytes": len(payload_bytes),
        "etag": "etag-clean-test",
    })
    materials.upsert(row)

    ModelArtifactRepository(app_module.DATA_DIR).save_config(
        ModelArtifactConfigPayload(
            storage_source_id=source_id,
            object_prefix="remote-execution",
            auto_upload_enabled=True,
        )
    )

    nodes = ServiceNodeRepository(app_module.shared_task_repository())
    node_id = f"clean-agent-{uuid.uuid4().hex[:8]}"
    _node, token = nodes.create({
        "node_id": node_id,
        "display_name": node_id,
        "connection_mode": "agent",
        "allowed_capabilities": ["cleaning"],
    })
    nodes.heartbeat(node_id, token, {
        "hostname": node_id,
        "reported_capabilities": ["cleaning"],
        "resources": {
            "memory": {"available_bytes": 8 * 1024**3},
            "disk": {"free_bytes": 100 * 1024**3},
            "gpu": {"available": False, "gpus": []},
        },
        "runtime": {},
    })

    selection = {
        "scope": "FILTERED",
        "filters": {"query": ".png"},
        "excluded_image_ids": [excluded_id],
    }
    preflight = client.post(
        f"/api/v47/projects/{project_id}/clean-runtime/preflight",
        json={"selection_mode": "selected", "selection_spec": selection},
    )
    preflight.raise_for_status()
    truth = preflight.json()
    assert truth["agent_available"] is True
    assert truth["selected_count"] == 1
    assert [source["storage_source_id"] for source in truth["sources"]] == [source_id]
    assert truth["eligible_nodes"][0]["node_id"] == node_id
    assert truth["eligible_nodes"][0]["idle"] is True
    assert truth["eligible_nodes"][0]["active_count"] == 0
    assert truth["eligible_nodes"][0]["resources"]["memory"]["available_bytes"] == 8 * 1024**3

    rejected = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"selection_mode": "selected", "selection_spec": {
            **selection, "repository_revision": truth["repository_revision"] - 1,
        }, "execution_mode": "agent"},
    )
    assert rejected.status_code == 409
    assert not app_module.shared_task_repository().list(
        project_id=project_id, kinds={TaskKind.MATERIAL_BATCH}, limit=20,
    ).items
    response = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={
            "selection_mode": "selected",
            "selection_spec": {**selection, "repository_revision": truth["repository_revision"]},
            "task_name": "portable remote clean",
            "execution_mode": "agent",
        },
    )
    response.raise_for_status()
    body = response.json()
    assert body["execution_mode"] == "agent"

    task = app_module.shared_task_repository().get(body["id"])
    assert task is not None
    assert task.kind is TaskKind.MATERIAL_BATCH
    assert tuple(task.required_capabilities) == ("agent.remote",)
    request = app_module.shared_task_artifacts().read_json(
        task.task_id, task.payload_ref, default={}
    )
    assert request["operation"] == "CLEAN"
    assert request["selection_spec"]["excluded_image_ids"] == [excluded_id]
    assert app_module._v47_frozen_clean_selection_ids(task.task_id) == [image_id]
    assert request["execution_mode"] == "agent"
    assert request["remote_execution"]["task_kind"] == "MATERIAL_BATCH"
    assert request["remote_execution"]["transport"] == "object-storage-v1"
    assert request["scheduling"] == {"mode": "auto", "node_id": "", "queue_policy": "normal"}

    # Once Agent execution starts its assignment row is released. Preflight must
    # still report the node busy from durable execution ownership.
    with app_module.shared_task_repository()._connect() as database:
        database.execute(
            """
            UPDATE tasks
               SET status='RUNNING',stage='REMOTE_CLEANING_ANALYZING',
                   progress=42,worker_id=?,lease_expires_at='2999-01-01T00:00:00+00:00'
             WHERE task_id=?
            """,
            (f"agent:{node_id}", task.task_id),
        )
    busy = client.post(
        f"/api/v47/projects/{project_id}/clean-runtime/preflight",
        json={"image_ids": [image_id]},
    )
    busy.raise_for_status()
    node_truth = next(row for row in busy.json()["eligible_nodes"] if row["node_id"] == node_id)
    assert node_truth["idle"] is False
    assert node_truth["active_count"] == 1
    assert node_truth["active_tasks"][0]["task_id"] == task.task_id
    assert node_truth["active_tasks"][0]["operation"] == "CLEAN"
    assert node_truth["active_tasks"][0]["preemptible"] is True


def test_upload_batch_clean_association_points_to_same_durable_task(client):
    project_id = _create_project(client, "upload-clean-unified-truth")
    uploaded = _upload(client, project_id, "needs-clean.png", "ready.png")
    clean_id = uploaded["uploaded"][0]["id"]
    ready_id = uploaded["uploaded"][1]["id"]

    response = client.post(
        f"/api/v55/projects/{project_id}/upload-batches/{uploaded['batch_id']}/decisions",
        json={"clean_image_ids": [clean_id], "ready_image_ids": [ready_id]},
    )
    response.raise_for_status()
    task_id = response.json()["clean_task_id"]
    assert task_id

    _assert_durable_clean_task(project_id, task_id, [clean_id])
    repeated = client.post(
        f"/api/v55/projects/{project_id}/upload-batches/{uploaded['batch_id']}/decisions",
        json={"clean_image_ids": [clean_id], "ready_image_ids": [ready_id]},
    )
    repeated.raise_for_status()
    assert repeated.json()["clean_task_id"] == task_id
    assert app_module.shared_task_repository().get(task_id).task_id == task_id


def test_upload_batch_clean_rejects_material_that_became_formally_annotated(client):
    project_id = _create_project(client, "upload-clean-unannotated-only")
    uploaded = _upload(client, project_id, "later-annotated.png")
    image_id = uploaded["uploaded"][0]["id"]
    app_module.write_annotation(
        project_id,
        image_id,
        [{"class_id": 0, "label": "target", "x1": 10, "y1": 10, "x2": 50, "y2": 50}],
        annotation_state="annotated",
        annotation_origin="manual",
    )
    response = client.post(
        f"/api/v55/projects/{project_id}/upload-batches/{uploaded['batch_id']}/decisions",
        json={"clean_image_ids": [image_id], "ready_image_ids": []},
    )
    assert response.status_code == 409
    assert "只允许把未标注素材" in str(response.json())


def test_clean_executes_through_real_fenced_material_worker(client):
    project_id = _create_project(client, "clean-real-fenced-worker")
    uploaded = _upload(client, project_id, "real-worker.png")
    image_id = uploaded["uploaded"][0]["id"]
    response = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"image_ids": [image_id], "task_name": "real worker clean"},
    )
    response.raise_for_status()
    task_id = response.json()["id"]

    scheduler, _repository, _artifacts = _materials_scheduler(project_id)
    for _ in range(10):
        current = app_module.shared_task_repository().get(task_id)
        assert current is not None
        if current.status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.PARTIAL_SUCCESS}:
            break
        assert scheduler.run_once() is True
    current = app_module.shared_task_repository().get(task_id)
    assert current is not None
    assert current.status is TaskStatus.SUCCEEDED, current.error
    assert current.stage == "succeeded"
    assert current.progress == 100

    result_response = client.get(f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/result")
    result_response.raise_for_status()
    body = result_response.json()
    assert body["task"]["status"] == "awaiting_confirmation"
    assert body["task"]["stage"] == "review"
    assert body["task"]["processed_images"] == 1
    assert body["task"]["progress"] == 100
    assert [item["image_id"] for item in body["result"]["items"]] == [image_id]

    durable_after_projection = app_module.shared_task_repository().get(task_id)
    assert durable_after_projection is not None
    assert durable_after_projection.status is TaskStatus.SUCCEEDED
    assert durable_after_projection.stage == "succeeded"


def test_clean_analysis_timeout_fails_one_image_and_continues_next(client, monkeypatch):
    project_id = _create_project(client, "clean-analysis-timeout-continues")
    uploaded = _upload(client, project_id, "timeout-first.png", "continue-second.png")
    image_ids = [item["id"] for item in uploaded["uploaded"]]
    response = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"image_ids": image_ids, "task_name": "timeout must not freeze batch"},
    )
    response.raise_for_status()
    task_id = response.json()["id"]

    class TimeoutThenAnalyzeRuntime:
        calls = 0

        def analyze(self, path, *, require_blur, content_sha256, check_active=None):
            type(self).calls += 1
            if check_active is not None:
                check_active()
            if type(self).calls == 1:
                raise CleaningAnalysisTimeout("CLEAN_ANALYSIS_TIMEOUT: simulated stalled image")
            return image_metrics(
                Path(path),
                require_blur=require_blur,
                content_sha256=content_sha256,
            )

        def close(self):
            return None

    monkeypatch.setattr(cleaning_batches, "CleaningAnalysisRuntime", TimeoutThenAnalyzeRuntime)
    scheduler, repository, artifacts = _materials_scheduler(project_id)
    assert scheduler.run_once() is True

    current = repository.get(task_id)
    assert current is not None
    assert current.status is TaskStatus.PARTIAL_SUCCESS, current.error
    assert current.progress == 100

    result = artifacts.read_json(task_id, "result.json", default={})
    assert result["total"] == 2
    assert result["processed"] == 2
    assert result["succeeded"] == 1
    assert result["failed"] == 1
    assert TimeoutThenAnalyzeRuntime.calls == 2

    states = [app_module.material_store(project_id).get(image_id)["clean_status"] for image_id in image_ids]
    assert states.count("failed") == 1
    completed_states = [state for state in states if state != "failed"]
    assert len(completed_states) == 1
    assert completed_states[0] in {"passed", "needs_review"}


def test_clean_retry_contract_resets_interrupted_running_rows_for_preemption_recovery():
    import inspect
    from platform_core.material_batches import MaterialBatchHandler
    source = inspect.getsource(MaterialBatchHandler._run)
    assert 'retry_states = ("failed", "running") if operation is BatchOperation.CLEAN else ("failed",)' in source


def test_clean_prepare_contract_persists_node_scheduling():
    import inspect
    from platform_core import material_batches
    source = inspect.getsource(material_batches.prepare_batch)
    assert 'request_payload["scheduling"]' in source
    assert '"queue_policy": queue_policy' in source


def test_clean_confirmation_rejects_changed_content_without_deleting_or_marking_processed(client):
    project_id = _create_project(client, "clean-confirm-changed-content")
    uploaded = _upload(client, project_id, "stale-review.png")
    image_id = uploaded["uploaded"][0]["id"]
    task = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"image_ids": [image_id], "task_name": "stale result guard"},
    )
    task.raise_for_status()
    task_id = task.json()["id"]
    scheduler, _, _ = _materials_scheduler(project_id)
    for _ in range(12):
        current = app_module.shared_task_repository().get(task_id)
        if current.status in {TaskStatus.SUCCEEDED, TaskStatus.PARTIAL_SUCCESS, TaskStatus.FAILED}:
            break
        assert scheduler.run_once()
    current = app_module.shared_task_repository().get(task_id)
    assert current.status is TaskStatus.SUCCEEDED
    old_result = client.get(
        f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/result"
    ).json()["result"]["items"][0]
    assert old_result["source_content_sha256"]
    materials = app_module.material_store(project_id)
    original = materials.get(image_id)
    assert original["content_sha256"] == old_result["source_content_sha256"]

    # Rescan may preserve the image ID and replace its source content.
    materials.patch({image_id: {"content_sha256": "f" * 64}})
    for delete_ids in ([], [image_id]):
        response = client.post(
            f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/confirm",
            json={"delete_ids": delete_ids},
        )
        assert response.status_code == 409, response.text
        assert ("MATERIAL_DELETE_PREVIEW_REQUIRED" if delete_ids else "素材内容已变化") in response.text
        row = materials.get(image_id)
        assert row is not None
        assert row.get("processing_status") != "processed"
        assert row.get("cleaned_at") is None


def test_clean_confirmation_requires_complete_success_evidence(client):
    project_id = _create_project(client, "clean-confirm-failed-row")
    uploaded = _upload(client, project_id, "pending.png")
    image_id = uploaded["uploaded"][0]["id"]
    task = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks",
        json={"image_ids": [image_id], "task_name": "not scanned"},
    )
    task.raise_for_status()
    task_id = task.json()["id"]
    response = client.post(
        f"/api/v47/projects/{project_id}/clean-tasks/{task_id}/confirm",
        json={"delete_ids": []},
    )
    assert response.status_code == 409, response.text
    assert app_module.material_store(project_id).get(image_id).get("cleaned_at") is None


def test_clean_confirmation_skips_only_frozen_ids_after_governed_delete(client):
    project_id=_create_project(client,'clean-skip-retired')
    uploaded=_upload(client,project_id,'keep.png','skip.png')['uploaded']
    keep_id,skip_id=[row['id'] for row in uploaded]
    task=client.post(f'/api/v47/projects/{project_id}/clean-tasks',json={'image_ids':[keep_id,skip_id]}).json()
    task_id=task['id'];scheduler,repository,_=_materials_scheduler(project_id)
    for _ in range(20):
        if repository.get(task_id).status is TaskStatus.SUCCEEDED:
            break
        assert scheduler.run_once()
    assert repository.get(task_id).status is TaskStatus.SUCCEEDED
    base=f'/api/v62/projects/{project_id}/material-batches'
    estimate=client.post(base+'/estimate',json={'operation':'DELETE_INDEX','selection_spec':{'scope':'SELECTED','image_ids':[skip_id]}}).json()
    preview=estimate['deletion_preview']
    created=client.post(base,json={'operation':'DELETE_INDEX','selection_spec':estimate['selection_spec'],
        'options':{'deletion_plan_id':preview['plan_id'],'confirmation_credential':preview['confirmation_credential']}})
    assert created.status_code==202,created.text
    for _ in range(20):
        if repository.get(created.json()['task_id']).status is TaskStatus.SUCCEEDED:
            break
        assert scheduler.run_once()
    assert repository.get(created.json()['task_id']).status is TaskStatus.SUCCEEDED
    assert app_module.material_store(project_id).get(skip_id) is None
    url=f'/api/v47/projects/{project_id}/clean-tasks/{task_id}/confirm'
    rejected=client.post(url,json={'delete_ids':[],'skip_image_ids':['foreign-id']})
    assert rejected.status_code==409,rejected.text
    confirmed=client.post(url,json={'delete_ids':[],'skip_image_ids':[skip_id]})
    assert confirmed.status_code==200,confirmed.text
    assert confirmed.json()['processed_ids']==[keep_id]
    assert app_module.material_store(project_id).get(keep_id)['processing_status']=='processed'
    assert (app_module.project_dir(project_id)/uploaded[1]['object_key']).is_file()


def test_clean_retry_resets_only_stale_success_and_removes_duplicate_index(tmp_path):
    from types import SimpleNamespace

    from platform_core.cleaning import DurableHashIndex
    from platform_core.cleaning_batches import (
        _save_result, reset_stale_clean_successes,
    )
    from platform_core.material_batches import BatchSelection

    class Artifacts:
        def append_log(self, *_args):
            pass

    context = SimpleNamespace(
        task=SimpleNamespace(task_id="clean-retry", log_ref="logs/task.log"),
        artifacts=Artifacts(),
    )

    content = {
        "changed": "a" * 64,
        "stable": "b" * 64,
        "unverified": "c" * 64,
    }
    live = {
        "changed": "f" * 64,
        "stable": "b" * 64,
        "unverified": "c" * 64,
    }

    class Materials:
        def get_many(self, ids):
            return [
                {"id": image_id, "content_sha256": live[image_id]}
                for image_id in ids
            ]

    manifest = BatchSelection(tmp_path / "selection.sqlite3")
    try:
        index = DurableHashIndex(manifest.database, lambda: None)
        for image_id in ("changed", "stable", "unverified"):
            manifest.database.execute(
                "INSERT INTO selection(image_id,state) VALUES (?,'succeeded')",
                (image_id,),
            )
            result = {
                "image_id": image_id, "status": "succeeded",
                "metrics": (
                    {"sha256": content[image_id], "dhash": 7}
                    if image_id != "unverified" else {}
                ),
                "issues": [{"code": "too_dark"}] if image_id == "changed" else [],
            }
            _save_result(manifest, image_id, result, index, near_indexed=True)

        assert manifest.summary()["succeeded"] == 3
        assert int(manifest.database.execute(
            "SELECT value FROM meta WHERE key='clean_flagged'"
        ).fetchone()[0]) == 1

        reset_stale_clean_successes(
            context, manifest, Materials(), lambda *_args: None,
        )

        states = dict(manifest.database.execute(
            "SELECT image_id,state FROM selection"
        ).fetchall())
        assert states == {
            "changed": "pending", "stable": "succeeded",
            "unverified": "pending",
        }
        remaining = [
            row[0] for row in manifest.database.execute(
                "SELECT image_id FROM clean_results ORDER BY image_id"
            ).fetchall()
        ]
        assert remaining == ["stable"]
        assert [
            row[0] for row in manifest.database.execute(
                "SELECT image_id FROM clean_hashes ORDER BY image_id"
            ).fetchall()
        ] == ["stable"]
        assert [
            row[0] for row in manifest.database.execute(
                "SELECT DISTINCT image_id FROM clean_bands"
            ).fetchall()
        ] == ["stable"]
        assert int(manifest.database.execute(
            "SELECT value FROM meta WHERE key='clean_flagged'"
        ).fetchone()[0]) == 0

        # A second retry does not re-analyze or reset unchanged successful evidence.
        reset_stale_clean_successes(
            context, manifest, Materials(), lambda *_args: None,
        )
        assert dict(manifest.database.execute(
            "SELECT image_id,state FROM selection"
        ).fetchall()) == states
        assert manifest.summary()["succeeded"] == 1
    finally:
        manifest.close()

def test_clean_all_annotation_filter_keeps_legacy_explicit_ids(client):
    project = _create_project(client, "clean-selection-and-status")
    result = _upload(client, project, "alpha-one.png", "alpha-two.png", "other.png")
    first, second, other = [row["id"] for row in result["uploaded"]]
    app_module.write_annotation(
        project, first, [{"class_id": 0, "label": "target", "x1": 0, "y1": 0, "x2": 60, "y2": 60}],
        annotation_state="annotated",
    )
    app_module.write_annotation(project, second, [], annotation_state="confirmed_empty")
    base = f"/api/v61/projects/{project}/materials"
    listing = client.get(base, params={"annotation_state": "all", "query": "alpha", "page": 1, "page_size": 1})
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 2 and listing.json()["has_next"] is True
    statistics = client.get(base + "/annotation-counts", params={"annotation_state": "all", "query": "alpha"})
    assert statistics.status_code == 200, statistics.text
    assert statistics.json() == {"total": 2, "annotated": 1, "confirmed_empty": 1, "unannotated": 0, "unknown": 0}
    assert client.get(base + "/annotation-counts", params={"query": "absent"}).json()["total"] == 0

    clean = f"/api/v47/projects/{project}/clean-tasks"
    legacy = {"clean_scope": "selected", "selection_mode": "selected", "image_ids": [first, second],
              "selection_spec": {"scope": "SELECTED", "image_ids": [second, first, first],
                                 "filters": {"annotation_state": "all"}}}
    conflicted = client.post(clean, json={**legacy, "image_ids": [other]})
    assert conflicted.status_code == 409, conflicted.text
    preflight = client.post(f"/api/v47/projects/{project}/clean-runtime/preflight", json=legacy)
    assert preflight.status_code == 200 and preflight.json()["selected_count"] == 2, preflight.text
    legacy["selection_spec"]["repository_revision"] = preflight.json()["repository_revision"]
    accepted = client.post(clean, json=legacy)
    assert accepted.status_code in (200, 202), accepted.text
    task_id = accepted.json()["id"]
    _assert_durable_clean_task(project, task_id, [first, second])
    assert set(app_module._v47_frozen_clean_selection_ids(task_id)) == {first, second}
    app_module.write_annotation(project, other, [], annotation_state="confirmed_empty")
    assert client.get(base + "/annotation-counts").json() == {
        "total": 3, "annotated": 1, "confirmed_empty": 2, "unannotated": 0, "unknown": 0,
    }
    stale = client.post(clean, json=legacy)
    assert stale.status_code == 409, stale.text
    assert set(app_module._v47_frozen_clean_selection_ids(task_id)) == {first, second}

def test_filtered_and_explicit_clean_selections_do_not_expand_past_twenty(client):
    project = _create_project(client, "clean-twenty-selection")
    dataset = client.post(f"/api/projects/{project}/datasets", json={"name": "Scope", "kind": "mixed"})
    dataset.raise_for_status()
    dataset_id = dataset.json()["id"]
    rows = [
        {"id": f"scope-{i:02d}", "filename": f"scope-{i:02d}.png", "dataset_id": dataset_id}
        for i in range(22)
    ]
    app_module.material_store(project).upsert_many(rows + [{"id": "other", "filename": "other.png"}])
    root = f"/api/v61/projects/{project}/materials"
    page = client.get(root, params={"dataset_id": dataset_id, "page": 2, "page_size": 10})
    assert page.status_code == 200 and page.json()["total"] == 22, page.text
    assert client.get(root + "/annotation-counts", params={"dataset_id": dataset_id}).json()["total"] == 22
    excluded = [rows[3]["id"], rows[10]["id"]]
    expected = {row["id"] for row in rows} - set(excluded)
    for selection in (
        {"scope": "SELECTED", "image_ids": sorted(expected), "filters": {"dataset_id": dataset_id}},
        {"scope": "FILTERED", "excluded_image_ids": excluded, "filters": {"dataset_id": dataset_id}},
    ):
        body = {"selection_mode": "selected", "selection_spec": selection, "clean_scope": "all"}
        preflight = client.post(f"/api/v47/projects/{project}/clean-runtime/preflight", json=body)
        assert preflight.status_code == 200 and preflight.json()["selected_count"] == 20, preflight.text
        selection["repository_revision"] = preflight.json()["repository_revision"]
        task = client.post(f"/api/v47/projects/{project}/clean-tasks", json=body)
        task.raise_for_status()
        assert set(app_module._v47_frozen_clean_selection_ids(task.json()["id"])) == expected
