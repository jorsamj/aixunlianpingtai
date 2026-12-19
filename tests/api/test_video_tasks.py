from pathlib import Path

import cv2
import numpy as np
import pytest
from filelock import FileLock

import app as app_module
from platform_core.task_runtime import TaskKind, TaskStatus


def make_video_bytes(tmp_path):
    path = tmp_path / "upload.avi"
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"MJPG"),
        6.0,
        (64, 48),
    )
    assert writer.isOpened()
    for index in range(12):
        writer.write(np.full((48, 64, 3), index * 15, dtype=np.uint8))
    writer.release()
    return path.read_bytes()


def test_create_video_task_only_persists_upload_and_enqueues(
    client,
    seeded_project,
    tmp_path,
    monkeypatch,
):
    project_id, _ = seeded_project

    class ForbiddenThread:
        def __init__(self, *args, **kwargs):
            raise AssertionError("HTTP route must not start a video thread")

    monkeypatch.setattr(app_module.threading, "Thread", ForbiddenThread)
    response = client.post(
        f"/api/v33/projects/{project_id}/video-tasks",
        files={"video": ("upload.avi", make_video_bytes(tmp_path), "video/x-msvideo")},
        data={
            "mode": "fixed_count",
            "fixed_count": "3",
            "dataset_id": "default",
            "split": "unassigned",
            "backend": "opencv",
            "priority": "7",
        },
    )
    assert response.status_code == 202
    task = response.json()
    assert task["kind"] == TaskKind.VIDEO_FRAMES.value
    assert task["status"] == TaskStatus.QUEUED.value
    assert task["priority"] == 7
    assert task["video_name"] == "upload.avi"
    assert task["mode"] == "fixed_count"
    assert task["fixed_count"] == 3
    assert "video_path" not in task
    assert "source_ref" not in task

    persisted = app_module.shared_task_repository().get(task["id"])
    assert persisted is not None
    payload = app_module.shared_task_artifacts().read_json(task["id"], persisted.payload_ref)
    assert payload["mode"] == "fixed_count"
    assert payload["fixed_count"] == 3
    assert not Path(payload["source_ref"]).is_absolute()
    assert app_module.shared_task_artifacts().artifact_path(task["id"], payload["source_ref"]).stat().st_size > 0


def test_video_task_list_and_cancel_use_persistent_repository(client, seeded_project, tmp_path):
    project_id, _ = seeded_project
    created = client.post(
        f"/api/v33/projects/{project_id}/video-tasks",
        files={"video": ("upload.avi", make_video_bytes(tmp_path), "video/x-msvideo")},
        data={"mode": "fixed_count", "fixed_count": "2", "backend": "opencv"},
    )
    assert created.status_code == 202
    task_id = created.json()["id"]

    listing = client.get(f"/api/v33/projects/{project_id}/video-tasks")
    assert listing.status_code == 200
    assert task_id in {item["id"] for item in listing.json()["items"]}
    cancelled = client.post(f"/api/v33/projects/{project_id}/video-tasks/{task_id}/stop")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == TaskStatus.CANCELLED.value
    assert app_module.shared_task_repository().get(task_id).status is TaskStatus.CANCELLED


def test_video_creation_request_reuses_one_task_and_binds_upload_identity(client, seeded_project):
    project_id, _ = seeded_project
    base = f"/api/v33/projects/{project_id}/video-tasks"
    identity = "native-video-request-01"
    form = {"mode": "fixed_count", "fixed_count": "3", "request_id": identity}
    lookup = f"{base}/by-request/{identity}"
    assert client.get(lookup).status_code == 404
    recovery = lookup + "?recovery=true"
    assert client.get(recovery).json() == {"request_id": identity, "state": "UNREGISTERED"}

    def submit(content=b"unchanged-video", **changes):
        return client.post(base, data={**form, **changes}, files={"video": ("input.mp4", content, "video/mp4")})

    first = submit()
    assert first.status_code == 202, first.text
    task_id = first.json()["id"]
    recovered = client.get(lookup)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["request_id"] == identity
    assert recovered.json()["task"]["id"] == task_id
    assert client.get(recovery).json()["state"] == "ACCEPTED"
    again = submit()
    assert again.status_code == 202, again.text
    assert again.json()["id"] == task_id
    assert submit(b"different-video").status_code == 409
    assert submit(fixed_count="4").status_code == 409
    assert [row["id"] for row in client.get(base).json()["items"]] == [task_id]
    task = app_module.shared_task_repository().get(task_id)
    artifacts = app_module.shared_task_artifacts()
    payload = artifacts.read_json(task_id, task.payload_ref)
    assert artifacts.artifact_path(task_id, payload["source_ref"]).read_bytes() == b"unchanged-video"
    assert client.post(f"{base}/{task_id}/stop").status_code == 200
    assert client.get(recovery).json()["state"] == "TERMINAL"
    assert app_module.shared_task_repository().delete_terminal(task_id, project_id=project_id, kind=TaskKind.VIDEO_FRAMES)
    assert client.get(recovery).json() == {"request_id": identity, "state": "RETIRED"}
    assert submit().status_code == 410


def test_video_creation_recovers_published_input_after_task_insert_interruption(client, seeded_project, monkeypatch):
    project_id, _ = seeded_project
    base = f"/api/v33/projects/{project_id}/video-tasks"
    identity = "native-video-interrupted-01"
    lookup = f"{base}/by-request/{identity}?recovery=true"
    form = {"mode": "fixed_count", "fixed_count": "3", "request_id": identity}
    artifacts = app_module.shared_task_artifacts()
    repository = app_module.shared_task_repository()
    task_id = None

    def submit(content=b"unchanged-video", **changes):
        return client.post(base, data={**form, **changes}, files={"video": ("input.mp4", content, "video/mp4")})

    def interrupt_insert(self, task, **kwargs):
        nonlocal task_id
        task_id = task.task_id
        assert artifacts.artifact_path(task_id, "inputs/input.mp4").read_bytes() == b"unchanged-video"
        raise RuntimeError("simulated interruption before TaskRepository registration")

    with monkeypatch.context() as patch:
        patch.setattr(type(repository), "create", interrupt_insert)
        with pytest.raises(RuntimeError, match="simulated interruption"):
            submit()

    assert task_id is not None and repository.get(task_id) is None
    assert client.get(lookup).json()["state"] == "STAGED"
    with FileLock(str(artifacts.artifact_path(task_id, "create.lock")), timeout=0):
        assert client.get(lookup).json()["state"] == "IN_FLIGHT"
        assert submit().status_code == 409
    assert submit(b"another--video").status_code == 409
    assert submit(fixed_count="4").status_code == 409
    published = artifacts.artifact_path(task_id, "inputs/input.mp4")
    published.write_bytes(b"another--video")
    assert submit().status_code == 409
    assert published.read_bytes() == b"another--video"
    published.write_bytes(b"unchanged-video")
    original_mtime = published.stat().st_mtime_ns
    replay = submit()
    assert replay.status_code == 202, replay.text
    assert replay.json()["id"] == task_id
    assert published.stat().st_mtime_ns == original_mtime


def run_until_terminal(scheduler, task_id, limit=12):
    """Drain the scheduler until this task is terminal; other queued tasks may exist."""
    from platform_core.task_runtime import TaskStatus

    terminal = {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED}
    for _ in range(limit):
        scheduler.run_once()
        task = app_module.shared_task_repository().get(task_id)
        if task is not None and task.status in terminal:
            return task
    raise AssertionError(f"video task {task_id} did not reach a terminal state")


def test_preview_video_http_pages_and_downloads_real_staged_frames(client, seeded_project, tmp_path):
    from platform_core.task_runtime import Scheduler
    from platform_core.video_tasks import VideoFrameHandler

    project, _ = seeded_project
    endpoint = f'/api/v33/projects/{project}/video-tasks'
    files = {'video': ('preview.avi', make_video_bytes(tmp_path), 'video/x-msvideo')}
    assert client.post(endpoint, files=files, data={'mode': 'fixed_count', 'fixed_count': '5001', 'ingestion_mode': 'preview'}).status_code == 422
    accepted = client.post(endpoint, files=files, data={'mode': 'fixed_count', 'fixed_count': '5', 'ingestion_mode': 'preview'})
    assert accepted.status_code == 202, accepted.text
    task_id = accepted.json()['task_id']
    repository = app_module.shared_task_repository()
    artifacts = app_module.shared_task_artifacts()
    scheduler = Scheduler(repository, artifacts, 'video-api-fixture',
                          {TaskKind.VIDEO_FRAMES: VideoFrameHandler(app_module.DATA_DIR)}, {'opencv'})
    staged = f'{endpoint}/{task_id}/staged-frames'
    assert client.get(staged).status_code == 409
    run_until_terminal(scheduler, task_id)
    page = client.get(staged, params={'limit': 2}).json()
    assert page['total'] == 5 and page['next_offset'] == 2
    next_page = client.get(staged, params={'limit': 2, 'offset': page['next_offset']}).json()
    assert len(next_page['items']) == 2 and page['revision'] == next_page['revision']
    assert next_page['items'][0]['frame_index'] > page['items'][-1]['frame_index']
    index = page['items'][0]['frame_index']
    image = client.get(f'{staged}/{index}/content?download=true')
    assert image.status_code == 200 and image.headers['content-type'] == 'image/jpeg'
    assert image.headers['content-disposition'].startswith('attachment;')
    assert cv2.imdecode(np.frombuffer(image.content, dtype=np.uint8), cv2.IMREAD_COLOR) is not None
    assert client.get(f'{staged}/12345/content').status_code == 404
    assert len(app_module.material_store(project).read().rows) == 1
    excluded = page['items'][-1]['frame_index']
    missing = next_page['items'][0]['frame_index']
    frames = artifacts.artifact_path(task_id, 'frames')
    path = next(frame for frame in frames.glob('*.jpg') if frame.name.endswith(f'_{missing:09d}.jpg'))
    content = path.read_bytes()
    path.unlink()
    request = {'manifest_revision': page['revision'], 'purpose': 'unclassified',
               'selection': {'mode': 'filtered', 'excluded_frame_indices': [excluded]}}
    assert client.post(staged + '/confirm', json={**request, 'manifest_revision': 'a' * 64}).status_code == 409
    accepted = client.post(staged + '/confirm', json=request)
    assert accepted.status_code == 202, accepted.text
    ingestion_id = accepted.json()['task_id']
    assert client.post(staged + '/confirm', json=request).json()['task_id'] == ingestion_id
    assert scheduler.run_once()
    partial = client.get(staged).json()
    states = {item['frame_index']: item['state'] for item in partial['items']}
    assert states[excluded] == 'EXCLUDED' and states[missing] == 'FAILED'
    assert partial['ingestion']['status'] == 'PARTIAL_SUCCESS'
    assert partial['ingestion']['result']['ingested_frames'] == 3
    path.write_bytes(content)
    assert client.post(staged + '/retry').status_code == 202
    assert scheduler.run_once()
    final = client.get(staged).json()
    assert final['ingestion']['status'] == 'SUCCEEDED'
    assert final['ingestion']['result']['ingested_frames'] == 4
    imported = [row for row in app_module.material_store(project).read().rows if row.get('video_task_id') == task_id]
    assert len(imported) == 4 and excluded not in {row['frame_index'] for row in imported}
    assert all(row['source_type'] == 'video_frame' and row['import_batch_id'] == task_id for row in imported)
    batch = client.get(f'/api/v61/projects/{project}/materials', params={'source_batch_id': task_id})
    assert batch.status_code == 200 and batch.json()['total'] == 4


@pytest.mark.parametrize('purpose', ['negative', 'positive'])
def test_video_preview_labeled_purpose_keeps_original_receipt_and_does_not_create_gt(client, seeded_project, tmp_path, purpose):
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.task_runtime import Scheduler
    from platform_core.video_tasks import VideoFrameHandler

    project, _ = seeded_project
    base = f'/api/v33/projects/{project}/video-tasks'
    category = client.post(f'/api/v61/projects/{project}/negative-pool/categories', json={'name':'视频背景'}).json()['id']
    upload = client.post(base, files={'video': ('preview.avi', make_video_bytes(tmp_path), 'video/x-msvideo')},
                         data={'mode': 'fixed_count', 'fixed_count': '2', 'ingestion_mode': 'preview'})
    assert upload.status_code == 202
    task = upload.json()['task_id']
    scheduler = Scheduler(app_module.shared_task_repository(), app_module.shared_task_artifacts(), 'video-purpose-fixture',
                          {TaskKind.VIDEO_FRAMES: VideoFrameHandler(app_module.DATA_DIR)}, {'opencv'})
    run_until_terminal(scheduler, task)
    endpoint = f'{base}/{task}/staged-frames'
    data = client.get(endpoint).json()
    frame = data['items'][0]['frame_index']
    payload = {'manifest_revision':data['revision'], 'purpose':purpose,
               'selection':{'mode':'explicit','frame_indices':[frame]}}
    if purpose == 'negative':
        payload['category_ids'] = [category]
    assert client.post(endpoint + '/confirm', json=payload).status_code == 422
    if purpose == 'negative':
        payload['affirmative_negative'] = True
    else:
        payload['label_codes'] = ['fire']
    receipt = client.post(endpoint + '/confirm', json=payload)
    assert receipt.status_code == 202, receipt.text
    original_id = receipt.json()['task_id']
    assert client.post(endpoint + '/confirm', json=payload).json()['task_id'] == original_id
    changed = {key: value for key, value in payload.items() if key not in ('label_codes', 'category_ids', 'affirmative_negative')}
    assert client.post(endpoint + '/confirm', json={**changed, 'purpose':'unclassified'}).status_code == 409
    assert scheduler.run_once()
    result = client.get(endpoint).json()
    assert result['ingestion']['task_id'] == original_id
    imported = result['items'][0]
    assert imported['state'] == 'IMPORTED'
    assert result['items'][1]['state'] == 'EXCLUDED'
    repository = app_module.material_store(project)
    pool_members = open_negative_pool(repository).query(category_ids=[category], ids_only=True)['items']
    if purpose == 'negative':
        assert pool_members == [imported['material_id']]
    else:
        assert not pool_members
        assert repository.get_many([imported['material_id']])[0]['upload_intended_label_codes'] == ['fire']
    annotations = AnnotationRepository(app_module.DATA_DIR / 'projects' / project)
    assert annotations.get(imported['material_id'])['annotation_state'] == 'unannotated'

def test_video_create_without_ingestion_mode_keeps_legacy_auto_ingest(client, seeded_project, tmp_path):
    """Old clients that never send ingestion_mode keep the original auto-ingest contract."""
    project_id, _ = seeded_project
    endpoint = f"/api/v33/projects/{project_id}/video-tasks"
    files = {"video": ("legacy.avi", make_video_bytes(tmp_path), "video/x-msvideo")}
    legacy = client.post(endpoint, files=files, data={"mode": "fixed_count", "fixed_count": "2", "backend": "opencv"})
    assert legacy.status_code == 202, legacy.text
    task_id = legacy.json()["id"]
    persisted = app_module.shared_task_repository().get(task_id)
    payload = app_module.shared_task_artifacts().read_json(task_id, persisted.payload_ref)
    assert "ingestion_mode" not in payload or payload.get("ingestion_mode") != "preview"
    preview = client.post(endpoint, files=files, data={"mode": "fixed_count", "fixed_count": "2", "ingestion_mode": "preview"})
    assert preview.status_code == 202, preview.text
    preview_id = preview.json()["id"]
    preview_task = app_module.shared_task_repository().get(preview_id)
    preview_payload = app_module.shared_task_artifacts().read_json(preview_id, preview_task.payload_ref)
    assert preview_payload["ingestion_mode"] == "preview"
    assert client.post(endpoint, files=files, data={"mode": "fixed_count", "fixed_count": "2", "ingestion_mode": "other"}).status_code == 422
