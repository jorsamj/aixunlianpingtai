"""Multipart ZIP upload controls must align UI actions and durable server truth."""
from platform_core.material_ingestion_service import MaterialIngestionService

import io
import json
import sqlite3
import threading
import time
import zipfile

import pytest


@pytest.fixture
def isolated_material_tasks(tmp_path, monkeypatch):
    """Keep this test file's queued MATERIAL_IMPORT rows out of the shared CI task DB."""
    import app as app_module
    from platform_core.task_runtime import TaskRepository
    from platform_core.task_runtime.artifacts import ArtifactStore

    repository = TaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    monkeypatch.setattr(app_module, "shared_task_repository", lambda: repository)
    monkeypatch.setattr(app_module, "shared_task_artifacts", lambda: artifacts)
    return repository


def _project(client):
    response = client.post('/api/projects', json={
        'name': 'multipart-controls', 'description': '', 'labels': [],
    })
    response.raise_for_status()
    return response.json()['id']


def _create(client, project_id, **overrides):
    payload = {'file_name': 'sample.zip', 'file_size': 8 * 1024 * 1024 + 1,
               'part_size': 8 * 1024 * 1024, 'fingerprint': 'fingerprint-v2'}
    payload.update(overrides)
    return client.post(f'/api/v19/projects/{project_id}/datasets/default/import/uploads', json=payload)


def _upload_part_and_complete(client, project_id, *, fingerprint, name='delegated.zip', payload=b'0123456789', complete=True, **overrides):
    body = {'file_name': name, 'file_size': len(payload), 'part_size': 4 * 1024 * 1024, 'fingerprint': fingerprint}
    body.update(overrides)
    created = client.post(f'/api/v19/projects/{project_id}/datasets/default/import/uploads', json=body)
    assert created.status_code == 200, created.text
    session = created.json()
    uploaded = client.put(
        f"/api/v19/projects/{project_id}/import/uploads/{session['upload_id']}/parts/0",
        content=payload,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    response = None
    if complete:
        response = client.post(
            f"/api/v19/projects/{project_id}/import/uploads/{session['upload_id']}/complete"
        )
        assert response.status_code == 202, response.text
    return body, session, response


def _task_count(project_id):
    import app as app_module
    repository = app_module.shared_task_repository()
    with sqlite3.connect(str(repository.path)) as database:
        return database.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id=? AND kind='MATERIAL_IMPORT'",
            (project_id,),
        ).fetchone()[0]


def _stored_bytes(project_id, upload_id):
    import app as app_module
    job_file = app_module.v19_job_file(project_id, upload_id)
    upload_file = app_module.project_dir(project_id) / 'import_uploads' / upload_id / 'upload.json'
    return job_file.read_bytes(), upload_file.read_bytes()


def test_reselect_after_worker_delegation_is_read_only_and_complete_stays_idempotent(client, monkeypatch, isolated_material_tasks):
    import app as app_module
    project_id = _project(client)
    body, session, completed = _upload_part_and_complete(client, project_id, fingerprint='delegated-readonly')
    upload_id = session['upload_id']
    raw = app_module.v19_read_job(project_id, upload_id)
    assert raw['status'] == 'merging'
    assert raw['finalize_execution_owner'] == 'worker'
    task_id = raw['finalize_task_id']
    assert _task_count(project_id) == 1
    before = _stored_bytes(project_id, upload_id)

    reselected = _create(client, project_id, **body)
    assert reselected.status_code == 200, reselected.text
    assert reselected.json()['upload_id'] == upload_id
    assert reselected.json()['job']['id'] == upload_id
    assert reselected.json()['job']['status'] == 'merging'
    after = _stored_bytes(project_id, upload_id)
    assert after == before, 'read-only reselect must not rewrite session/job metadata or TTL'
    assert _task_count(project_id) == 1

    paused = client.post(f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/pause')
    assert paused.status_code == 409
    late_put = client.put(
        f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/parts/0',
        content=b'0123456789',
    )
    assert late_put.status_code == 409
    assert _stored_bytes(project_id, upload_id) == after

    # Repeated complete keeps the original durable task and does not dispatch again.
    monkeypatch.setattr(app_module, '_v19_schedule_multipart_finalize', lambda *_a, **_k: (_ for _ in ()).throw(AssertionError('worker task must not fall back to Web finalize')))
    replay = client.post(f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/complete')
    assert replay.status_code == 202, replay.text
    assert replay.json()['status'] == 'merging'
    replay_raw = app_module.v19_read_job(project_id, upload_id)
    assert replay_raw['finalize_task_id'] == task_id
    assert _task_count(project_id) == 1


def test_complete_and_pause_are_serialized_in_both_orders(client, isolated_material_tasks):
    import app as app_module
    project_id = _project(client)

    body, session, _ = _upload_part_and_complete(client, project_id, fingerprint='pause-after-delegation')
    assert client.post(f"/api/v19/projects/{project_id}/import/uploads/{session['upload_id']}/pause").status_code == 409
    assert app_module.v19_read_job(project_id, session['upload_id'])['status'] == 'merging'

    body2, session2, _ = _upload_part_and_complete(client, project_id, fingerprint='complete-after-pause', complete=False)
    paused = client.post(f"/api/v19/projects/{project_id}/import/uploads/{session2['upload_id']}/pause")
    assert paused.status_code == 200
    rejected = client.post(f"/api/v19/projects/{project_id}/import/uploads/{session2['upload_id']}/complete")
    assert rejected.status_code == 409
    assert app_module.v19_read_job(project_id, session2['upload_id'])['status'] == 'paused'


def test_finalize_admission_failure_windows_recover_same_task(client, monkeypatch, isolated_material_tasks):
    import app as app_module
    project_id = _project(client)
    repository = app_module.shared_task_repository()
    original_create = repository.create

    # A: failure before the task transaction commits leaves the upload resumable.
    body, session, _ = _upload_part_and_complete(client, project_id, fingerprint='fail-before-admit', complete=False)
    upload_id = session['upload_id']
    before_failure = _stored_bytes(project_id, upload_id)

    def fail_before(*args, **kwargs):
        raise RuntimeError('simulated task create failure')

    with monkeypatch.context() as ctx:
        ctx.setattr(repository, 'create', fail_before)
        try:
            client.post(f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/complete')
            raise AssertionError('expected failure')
        except RuntimeError as error:
            assert 'simulated task create failure' in str(error)
    assert _stored_bytes(project_id, upload_id) == before_failure
    assert app_module.v19_read_job(project_id, upload_id)['status'] == 'uploading'
    retried = client.post(f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/complete')
    assert retried.status_code == 202, retried.text
    assert retried.json()['status'] == 'merging'
    assert _task_count(project_id) >= 1

    # B/C: pre-admit writes the worker marker, then the transaction rolls back.
    project_b = _project(client)
    body_b, session_b, _ = _upload_part_and_complete(client, project_b, fingerprint='fail-after-marker', complete=False)
    upload_b = session_b['upload_id']

    def fail_after_marker(record, *, artifacts=None, pre_admit=None):
        def wrapped(database):
            if pre_admit is not None:
                pre_admit(database)
            raise RuntimeError('simulated transaction rollback after marker')

        return original_create(record, artifacts=artifacts, pre_admit=wrapped)

    with monkeypatch.context() as ctx:
        ctx.setattr(repository, 'create', fail_after_marker)
        try:
            client.post(f'/api/v19/projects/{project_b}/import/uploads/{upload_b}/complete')
            raise AssertionError('expected rollback')
        except RuntimeError as error:
            assert 'simulated transaction rollback after marker' in str(error)
    marked = app_module.v19_read_job(project_b, upload_b)
    assert marked['status'] == 'merging'
    assert marked['finalize_execution_owner'] == 'worker'
    task_id = marked['finalize_task_id']
    assert repository.get(task_id) is None
    # Late PUT is already blocked by the durable worker marker even though the task row is absent.
    assert client.put(f'/api/v19/projects/{project_b}/import/uploads/{upload_b}/parts/0', content=b'0123456789').status_code == 409
    # The durable recovery path recreates the same deterministic task.
    recovered = client.post(f'/api/v19/projects/{project_b}/import/uploads/{upload_b}/complete')
    assert recovered.status_code == 202, recovered.text
    assert recovered.json()['status'] == 'merging'
    recovered_job = app_module.v19_read_job(project_b, upload_b)
    assert recovered_job['finalize_task_id'] == task_id
    assert repository.get(task_id) is not None
    # C/D: a lost complete response is recovered by reselect + duplicate complete without a second task.
    reselected = _create(client, project_b, **body_b)
    assert reselected.status_code == 200
    assert reselected.json()['upload_id'] == upload_b
    assert reselected.json()['job']['status'] == 'merging'
    replay = client.post(f'/api/v19/projects/{project_b}/import/uploads/{upload_b}/complete')
    assert replay.status_code == 202
    assert app_module.v19_read_job(project_b, upload_b)['finalize_task_id'] == task_id


def _mutate_upload_job(project_id, upload_id, **changes):
    import app as app_module
    job = app_module.v19_read_job(project_id, upload_id)
    job.update(changes)
    app_module.v19_write_job(project_id, job)
    return job


def _mark_upload_session_completed(project_id, upload_id):
    import app as app_module
    path = app_module.project_dir(project_id) / 'import_uploads' / upload_id / 'upload.json'
    meta = json.loads(path.read_text(encoding='utf-8'))
    meta.update(status='completed', sha256='a' * 64, completed_at='2026-12-31T00:00:00Z', expires_at=None)
    path.write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')


def _same_file_body(fingerprint='terminal-reselect'):
    return {'file_name': 'reimport.zip', 'file_size': 10, 'part_size': 4 * 1024 * 1024,
            'fingerprint': fingerprint}


def test_terminal_or_cancelling_history_does_not_block_fresh_upload(client, isolated_material_tasks):
    import app as app_module
    project_id = _project(client)
    body, session, _ = _upload_part_and_complete(
        client, project_id, fingerprint='terminal-reselect', name='reimport.zip', complete=True,
    )
    upload_id = session['upload_id']
    for status in ('merging', 'validating', 'selecting', 'running'):
        _mutate_upload_job(project_id, upload_id, status=status)
        before = _stored_bytes(project_id, upload_id)
        reselected = _create(client, project_id, **body)
        assert reselected.status_code == 200, (status, reselected.text)
        assert reselected.json()['upload_id'] == upload_id
        assert reselected.json()['job']['status'] == status
        assert _stored_bytes(project_id, upload_id) == before

    # Nonterminal cancelling task stays read-only; it must not be bypassed by a new duplicate.
    _mutate_upload_job(project_id, upload_id, status='merging', cancel_requested=True)
    before = _stored_bytes(project_id, upload_id)
    cancelling = _create(client, project_id, **body)
    assert cancelling.status_code == 200, cancelling.text
    assert cancelling.json()['upload_id'] == upload_id
    assert cancelling.json()['job']['cancel_requested'] is True
    assert _stored_bytes(project_id, upload_id) == before

    # A real completed terminal record (worker owner retained) must not block a fresh upload.
    done_project = _project(client)
    done_body, done_session, _ = _upload_part_and_complete(
        client, done_project, fingerprint='terminal-done', name='reimport.zip', complete=True,
    )
    done_id = done_session['upload_id']
    _mutate_upload_job(done_project, done_id, status='done', phase='DONE', progress=100)
    _mark_upload_session_completed(done_project, done_id)
    old_before = _stored_bytes(done_project, done_id)
    fresh = _create(client, done_project, **done_body)
    assert fresh.status_code == 200, fresh.text
    fresh_id = fresh.json()['upload_id']
    assert fresh_id != done_id
    assert fresh.json()['job']['status'] == 'uploading'
    assert fresh.json()['job']['id'] == fresh_id
    assert _stored_bytes(done_project, done_id) == old_before

    # Old completed + current active candidate: select the active one, never 409.
    again = _create(client, done_project, **done_body)
    assert again.status_code == 200, again.text
    assert again.json()['upload_id'] == fresh_id
    assert again.json()['job']['status'] == 'uploading'

    # Failed terminal record with retained worker owner also allows fresh upload.
    failed_project = _project(client)
    failed_body, failed_session, _ = _upload_part_and_complete(
        client, failed_project, fingerprint='terminal-failed', name='reimport.zip', complete=True,
    )
    failed_id = failed_session['upload_id']
    _mutate_upload_job(failed_project, failed_id, status='failed', error='worker failed')
    failed_before = _stored_bytes(failed_project, failed_id)
    failed_fresh = _create(client, failed_project, **failed_body)
    assert failed_fresh.status_code == 200, failed_fresh.text
    assert failed_fresh.json()['upload_id'] != failed_id
    assert failed_fresh.json()['job']['status'] == 'uploading'
    assert _stored_bytes(failed_project, failed_id) == failed_before

    # Cancelled terminal record allows fresh upload as before.
    cancelled_project = _project(client)
    cancelled_body, cancelled_session, _ = _upload_part_and_complete(
        client, cancelled_project, fingerprint='terminal-cancelled', name='reimport.zip', complete=False,
    )
    cancelled_id = cancelled_session['upload_id']
    cancelled = client.post(f'/api/v19/projects/{cancelled_project}/import/uploads/{cancelled_id}/cancel')
    assert cancelled.status_code == 200
    cancelled_fresh = _create(client, cancelled_project, **cancelled_body)
    assert cancelled_fresh.status_code == 200, cancelled_fresh.text
    assert cancelled_fresh.json()['upload_id'] != cancelled_id
    assert cancelled_fresh.json()['job']['status'] == 'uploading'


def test_put_and_reselect_reject_missing_corrupt_or_mismatched_job_without_writing(client):
    import app as app_module
    project_id = _project(client)
    root = app_module.project_dir(project_id) / 'import_uploads'

    def create_pending(fingerprint):
        response = _create(client, project_id, fingerprint=fingerprint, file_name=fingerprint + '.zip', file_size=10)
        assert response.status_code == 200, response.text
        return response.json()

    # Corrupt JSON: unreadable is not permission to upload or create a duplicate.
    corrupt = create_pending('corrupt-job')
    corrupt_id = corrupt['upload_id']
    corrupt_job_file = app_module.v19_job_file(project_id, corrupt_id)
    corrupt_job_file.write_text('{not-json', encoding='utf-8')
    before = _stored_bytes(project_id, corrupt_id)
    assert client.put(f'/api/v19/projects/{project_id}/import/uploads/{corrupt_id}/parts/0', content=b'0123456789').status_code == 503
    assert not (root / corrupt_id / 'parts' / '000000.part').exists()
    assert _stored_bytes(project_id, corrupt_id) == before
    assert _create(client, project_id, fingerprint='corrupt-job', file_name='corrupt-job.zip', file_size=10).status_code == 503
    assert _create(client, project_id, fingerprint='corrupt-job', file_name='corrupt-job.zip', file_size=10,
                   resume_upload_id=corrupt_id).status_code == 503
    assert _stored_bytes(project_id, corrupt_id) == before
    assert len(list(root.glob('*/upload.json'))) == 1

    # Mismatched job id is invalid state, never "no job means allowed".
    mismatch = create_pending('mismatch-job')
    mismatch_id = mismatch['upload_id']
    mismatch_job_file = app_module.v19_job_file(project_id, mismatch_id)
    bad_job = json.loads(mismatch_job_file.read_text(encoding='utf-8'))
    bad_job['id'] = 'other-id'
    mismatch_job_file.write_text(json.dumps(bad_job, ensure_ascii=False), encoding='utf-8')
    before = _stored_bytes(project_id, mismatch_id)
    assert client.put(f'/api/v19/projects/{project_id}/import/uploads/{mismatch_id}/parts/0', content=b'0123456789').status_code == 503
    assert not (root / mismatch_id / 'parts' / '000000.part').exists()
    assert _stored_bytes(project_id, mismatch_id) == before
    assert _create(client, project_id, fingerprint='mismatch-job', file_name='mismatch-job.zip', file_size=10).status_code == 503
    assert _stored_bytes(project_id, mismatch_id) == before

    # Missing business job: no compatible historical write without confirmed task identity.
    orphan_project = _project(client)
    orphan = _create(client, orphan_project, fingerprint='orphan-write', file_name='orphan-write.zip', file_size=10)
    assert orphan.status_code == 200
    orphan_id = orphan.json()['upload_id']
    app_module.v19_job_file(orphan_project, orphan_id).unlink()
    orphan_root = app_module.project_dir(orphan_project) / 'import_uploads'
    orphan_meta = orphan_root / orphan_id / 'upload.json'
    before = orphan_meta.read_bytes()
    assert client.put(f'/api/v19/projects/{orphan_project}/import/uploads/{orphan_id}/parts/0', content=b'0123456789').status_code == 404
    assert not (orphan_root / orphan_id / 'parts' / '000000.part').exists()
    assert orphan_meta.read_bytes() == before
    assert _create(client, orphan_project, fingerprint='orphan-write', file_name='orphan-write.zip', file_size=10).status_code == 409
    assert _create(client, orphan_project, fingerprint='orphan-write', file_name='orphan-write.zip', file_size=10,
                   resume_upload_id=orphan_id).status_code == 409
    assert len(list(orphan_root.glob('*/upload.json'))) == 1
    assert orphan_meta.read_bytes() == before


def test_cross_purpose_explicit_resume_is_rejected_without_side_effects_and_reuses_new_ids(client):
    import app as app_module
    project_id = _project(client)
    a = client.post(f'/api/v12/projects/{project_id}/algorithms', json={'name': 'Pool A'}).json()['algorithm']
    b = client.post(f'/api/v12/projects/{project_id}/algorithms', json={'name': 'Pool B'}).json()['algorithm']
    body, session, _ = _upload_part_and_complete(
        client, project_id, fingerprint='cross-purpose', file_name='cross.zip', file_size=10,
        complete=False, algorithm_id=a['id'],
    )
    upload_id = session['upload_id']
    assert client.post(f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/pause').status_code == 200
    before = _stored_bytes(project_id, upload_id)

    for overrides in (
        {'algorithm_id': b['id']},
        {'folder_confirmation': True},
        {'sample_classification': True},
    ):
        rejected = _create(client, project_id, fingerprint='cross-purpose', file_name='cross.zip', file_size=10,
                           resume_upload_id=upload_id, **overrides)
        assert rejected.status_code == 409, (overrides, rejected.text)
        assert _stored_bytes(project_id, upload_id) == before, overrides

    # Same-purpose resume still restores only the explicit session and its completed parts.
    resumed = _create(client, project_id, fingerprint='cross-purpose', file_name='cross.zip', file_size=10,
                      resume_upload_id=upload_id, algorithm_id=a['id'])
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()['upload_id'] == upload_id
    assert resumed.json()['completed_parts'] == [0]
    assert resumed.json()['status'] == 'uploading'
    assert resumed.json()['job']['upload_algorithm_id'] == a['id']
    assert client.post(f'/api/v19/projects/{project_id}/import/uploads/{upload_id}/pause').status_code == 200
    protected = _stored_bytes(project_id, upload_id)

    # A fresh ordinary/sample-classification selection creates independent sessions and leaves the negative task untouched.
    ordinary = _create(client, project_id, fingerprint='cross-purpose', file_name='cross.zip', file_size=10, folder_confirmation=True)
    assert ordinary.status_code == 200, ordinary.text
    ordinary_session = ordinary.json()
    assert ordinary_session['upload_id'] != upload_id
    assert ordinary_session['job']['folder_confirmation_requested'] is True
    assert not ordinary_session['job'].get('upload_algorithm_id')

    classified = _create(client, project_id, fingerprint='cross-purpose', file_name='cross.zip', file_size=10, sample_classification=True)
    assert classified.status_code == 200, classified.text
    classified_session = classified.json()
    assert classified_session['upload_id'] not in {upload_id, ordinary_session['upload_id']}
    assert classified_session['job']['upload_classification_requested'] is True
    assert not classified_session['job'].get('upload_algorithm_id')
    assert not classified_session['job'].get('folder_confirmation_requested')
    assert _stored_bytes(project_id, upload_id) == protected


def test_explicit_resume_rejects_bad_identity_expiry_orphan_and_legacy_mismatch_without_new_tasks(client):
    import app as app_module
    project_id = _project(client)
    body, session, _ = _upload_part_and_complete(
        client, project_id, fingerprint='resume-guard', file_name='guard.zip', file_size=10, complete=False,
    )
    upload_id = session['upload_id']
    project_root = app_module.project_dir(project_id) / 'import_uploads'
    count_before = len(list(project_root.glob('*/upload.json')))

    wrong_file = _create(client, project_id, fingerprint='other-fingerprint', file_name='guard.zip', file_size=10,
                         resume_upload_id=upload_id)
    assert wrong_file.status_code == 409
    wrong_name = _create(client, project_id, fingerprint='resume-guard', file_name='other.zip', file_size=10,
                         resume_upload_id=upload_id)
    assert wrong_name.status_code == 409
    missing = _create(client, project_id, fingerprint='resume-guard', file_name='guard.zip', file_size=10,
                      resume_upload_id='missing-upload-id')
    assert missing.status_code == 409
    assert len(list(project_root.glob('*/upload.json'))) == count_before

    # Legacy job without purpose keys: only a bare legacy request may resume it.
    job = app_module.v19_read_job(project_id, upload_id)
    for key in ('upload_algorithm_id', 'upload_classification_requested',
                'folder_confirmation_requested', 'signed_impact_requested'):
        job.pop(key, None)
    app_module.v19_write_job(project_id, job)
    before = _stored_bytes(project_id, upload_id)
    rejected = _create(client, project_id, fingerprint='resume-guard', file_name='guard.zip', file_size=10,
                       resume_upload_id=upload_id, folder_confirmation=True)
    assert rejected.status_code == 409
    assert _stored_bytes(project_id, upload_id) == before
    bare = _create(client, project_id, fingerprint='resume-guard', file_name='guard.zip', file_size=10,
                   resume_upload_id=upload_id)
    assert bare.status_code == 200, bare.text

    # An orphan session without its business job is never claimed by a bare resume.
    orphan = _create(client, project_id, fingerprint='orphan-session', file_name='orphan.zip', file_size=10)
    assert orphan.status_code == 200
    orphan_id = orphan.json()['upload_id']
    app_module.v19_job_file(project_id, orphan_id).unlink()
    orphan_resume = _create(client, project_id, fingerprint='orphan-session', file_name='orphan.zip', file_size=10,
                            resume_upload_id=orphan_id)
    assert orphan_resume.status_code == 409

    # Expired explicit resume is rejected under the existing expiry rule and creates nothing new.
    expired_body, expired_session, _ = _upload_part_and_complete(
        client, project_id, fingerprint='expired-resume', file_name='expired.zip', file_size=10, complete=False,
    )
    expired_id = expired_session['upload_id']
    meta_path = project_root / expired_id / 'upload.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    meta['expires_at'] = '2000-01-01T00:00:00Z'
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
    expired = _create(client, project_id, fingerprint='expired-resume', file_name='expired.zip', file_size=10,
                      resume_upload_id=expired_id)
    assert expired.status_code == 409
    assert not (project_root / expired_id).exists()


def test_concurrent_first_upload_same_purpose_shares_one_task_and_cross_purpose_stays_independent(client):
    import app as app_module
    project_id = _project(client)

    def concurrent_create(payloads):
        barrier = threading.Barrier(len(payloads))
        results = [None] * len(payloads)

        def worker(index, payload):
            barrier.wait(5)
            results[index] = client.post(
                f'/api/v19/projects/{project_id}/datasets/default/import/uploads',
                json={'file_name': 'concurrent.zip', 'file_size': 64,
                      'part_size': 4 * 1024 * 1024, **payload},
            )

        threads = [threading.Thread(target=worker, args=(i, payload))
                   for i, payload in enumerate(payloads)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        return results

    same = concurrent_create([
        {'fingerprint': 'concurrent-same', 'folder_confirmation': True},
        {'fingerprint': 'concurrent-same', 'folder_confirmation': True},
    ])
    assert all(response.status_code == 200 for response in same), [r.text for r in same]
    ids = {response.json()['upload_id'] for response in same}
    assert len(ids) == 1
    shared_id = next(iter(ids))
    assert len(list((app_module.project_dir(project_id) / 'import_uploads').glob(f'{shared_id}/upload.json'))) == 1
    assert app_module.v19_read_job(project_id, shared_id)['id'] == shared_id

    different = concurrent_create([
        {'fingerprint': 'concurrent-different', 'folder_confirmation': True},
        {'fingerprint': 'concurrent-different', 'sample_classification': True},
    ])
    assert all(response.status_code == 200 for response in different), [r.text for r in different]
    different_ids = {response.json()['upload_id'] for response in different}
    assert len(different_ids) == 2
    for response in different:
        row = response.json()
        assert row['job']['id'] == row['upload_id']
    assert different_ids.isdisjoint({shared_id})


def _selecting_job(client, project_id, name):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr(f'images/{name}.jpg', b'scan-only-image')
    return client.post(
        f'/api/v19/projects/{project_id}/datasets/default/import/jobs',
        files={'file': (f'{name}.zip', archive.getvalue(), 'application/zip')},
    )


def test_pause_resume_cancel_preserves_only_intended_zip_session(client):
    project_id = _project(client)
    response = _create(client, project_id)
    response.raise_for_status()
    upload_id = response.json()['upload_id']
    prefix = f'/api/v19/projects/{project_id}/import/uploads/{upload_id}'

    uploaded = client.put(prefix + '/parts/0', content=b'x' * (8 * 1024 * 1024))
    assert uploaded.status_code == 200
    pause = client.post(prefix + '/pause')
    assert pause.status_code == 200
    assert pause.json()['status'] == 'paused'
    assert pause.json()['completed_parts'] == [0]
    assert client.put(prefix + '/parts/1', content=b'z').status_code == 422
    assert client.post(prefix + '/complete').status_code == 409

    # Wrong identity cannot silently create a second business task.
    mismatch = _create(client, project_id, fingerprint='other', resume_upload_id=upload_id)
    assert mismatch.status_code == 409
    resumed = _create(client, project_id, resume_upload_id=upload_id)
    assert resumed.status_code == 200
    assert resumed.json()['upload_id'] == upload_id
    assert resumed.json()['completed_parts'] == [0]
    assert resumed.json()['status'] == 'uploading'

    cancel = client.post(prefix + '/cancel')
    assert cancel.status_code == 200
    assert cancel.json()['status'] == 'cancelled'
    assert cancel.json()['completed_parts'] == []
    assert cancel.json()['received_bytes'] == 0
    assert client.post(prefix + '/cancel').status_code == 200
    assert client.post(prefix + '/complete').status_code == 409

    import app as app_module
    assert app_module.v19_read_job(project_id, upload_id)['status'] == 'cancelled'
    parts = app_module.project_dir(project_id) / 'import_uploads' / upload_id / 'parts'
    assert not list(parts.glob('*.part'))


def test_legacy_upload_cancel_preserves_nonterminal_server_truth(client, monkeypatch):
    project_id = _project(client)
    import app as app_module

    monkeypatch.setattr(MaterialIngestionService, '_v19_cancel_import_job', staticmethod(lambda *_args, **_kwargs: {
        'id': 'racing-upload', 'status': 'merging', 'phase': 'MERGE',
        'cancel_requested': True, 'cleanup_status': 'pending',
    }))
    response = client.post(
        f'/api/v19/projects/{project_id}/import/uploads/racing-upload/cancel',
    )
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'merging'
    assert body['cancel_requested'] is True
    assert body['cleanup_status'] == 'pending'
    assert 'completed_parts' not in body


def test_unified_cancel_is_idempotent_and_cleans_only_selected_uncommitted_job(client):
    project_id = _project(client)
    first = _selecting_job(client, project_id, 'first')
    second = _selecting_job(client, project_id, 'second')
    first.raise_for_status()
    second.raise_for_status()
    first_id = first.json()['id']
    second_id = second.json()['id']

    import app as app_module
    first_dir = app_module.v19_job_dir(project_id, first_id)
    second_dir = app_module.v19_job_dir(project_id, second_id)
    formal_sentinel = first_dir / 'formal-material.keep'
    formal_sentinel.write_text('not owned by the ZIP scratch cleanup', encoding='utf-8')
    assert (first_dir / 'source.zip').is_file()
    assert (second_dir / 'source.zip').is_file()

    endpoint = f'/api/v19/projects/{project_id}/import/jobs/{first_id}/cancel'
    cancelled = client.post(endpoint)
    assert cancelled.status_code == 200
    assert cancelled.json()['status'] == 'cancelled'
    assert cancelled.json()['cleanup_status'] == 'complete'
    assert (first_dir / 'job.json').is_file()
    assert not (first_dir / 'source.zip').exists()
    assert not (first_dir / 'scan-images.json').exists()
    assert not (first_dir / 'scan-class-samples.json').exists()
    assert formal_sentinel.read_text(encoding='utf-8') == 'not owned by the ZIP scratch cleanup'

    # A sibling task is outside the cancellation ownership boundary.
    assert (second_dir / 'source.zip').is_file()
    assert (second_dir / 'scan-images.json').is_file()

    repeated = client.post(endpoint)
    assert repeated.status_code == 200
    assert repeated.json()['status'] == 'cancelled'
    assert repeated.json()['cleanup_status'] == 'complete'


def test_cancel_cleanup_failure_is_reported_and_same_endpoint_retries(client, monkeypatch):
    project_id = _project(client)
    response = _selecting_job(client, project_id, 'cleanup-retry')
    response.raise_for_status()
    job_id = response.json()['id']

    import app as app_module
    from platform_core import v19_import_runtime as runtime
    original_cleanup = runtime._v19_cleanup_uncommitted_job
    attempts = 0

    def fail_once(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError('simulated cleanup lock')
        return original_cleanup(*args, **kwargs)

    monkeypatch.setattr(runtime, '_v19_cleanup_uncommitted_job', fail_once)
    endpoint = f'/api/v19/projects/{project_id}/import/jobs/{job_id}/cancel'

    failed = client.post(endpoint)
    assert failed.status_code == 200
    assert failed.json()['status'] == 'failed'
    assert failed.json()['cleanup_status'] == 'failed'
    assert 'simulated cleanup lock' in failed.json()['cleanup_error']
    assert (app_module.v19_job_dir(project_id, job_id) / 'source.zip').is_file()

    retried = client.post(endpoint)
    assert retried.status_code == 200
    assert retried.json()['status'] == 'cancelled'
    assert retried.json()['cleanup_status'] == 'complete'
    assert retried.json()['cleanup_error'] == ''
    assert not (app_module.v19_job_dir(project_id, job_id) / 'source.zip').exists()


def test_unified_cancel_rejects_commit_fence_and_completed_imports(client):
    project_id = _project(client)
    response = _selecting_job(client, project_id, 'commit-fence')
    response.raise_for_status()
    job_id = response.json()['id']

    import app as app_module
    job = app_module.v19_read_job(project_id, job_id)
    job.update(status='running', phase='DB_COMMIT')
    app_module.v19_write_job(project_id, job)

    rejected = client.post(f'/api/v19/projects/{project_id}/import/jobs/{job_id}/cancel')
    assert rejected.status_code == 409
    assert not app_module.v19_read_job(project_id, job_id).get('cancel_requested')

    job = app_module.v19_read_job(project_id, job_id)
    job.update(status='done', phase='DONE')
    app_module.v19_write_job(project_id, job)
    completed = client.post(f'/api/v19/projects/{project_id}/import/jobs/{job_id}/cancel')
    assert completed.status_code == 409


def test_start_and_cancel_are_serialized_by_the_same_job_fence(client, monkeypatch):
    project_id = _project(client)
    label = client.post(f'/api/projects/{project_id}/labels', json={'label': 'object'})
    assert label.status_code == 200
    response = _selecting_job(client, project_id, 'start-cancel-fence')
    response.raise_for_status()
    job_id = response.json()['id']

    import app as app_module
    entered_start = threading.Event()
    release_start = threading.Event()
    release_worker = threading.Event()
    original_start = app_module._material_ingestion_service()._v19_start_import_job_locked

    def blocking_start(*args, **kwargs):
        entered_start.set()
        assert release_start.wait(5)
        return original_start(*args, **kwargs)

    def parked_worker(*_args, **_kwargs):
        release_worker.wait(5)

    monkeypatch.setattr(MaterialIngestionService, '_v19_start_import_job_locked', staticmethod(blocking_start))
    monkeypatch.setattr(app_module, 'v19_import_worker', parked_worker)

    start_result = {}
    cancel_result = {}
    start_thread = threading.Thread(target=lambda: start_result.setdefault(
        'response', client.post(
            f'/api/v19/projects/{project_id}/import/jobs/{job_id}/start',
            json={'sample_type': 'positive', 'intended_label_codes': ['object']},
        ),
    ))
    cancel_thread = threading.Thread(target=lambda: cancel_result.setdefault(
        'response', client.post(
            f'/api/v19/projects/{project_id}/import/jobs/{job_id}/cancel',
        ),
    ))
    start_thread.start()
    assert entered_start.wait(5)
    cancel_thread.start()
    time.sleep(0.1)
    assert cancel_thread.is_alive(), 'cancel must wait while start owns the stop fence'

    release_start.set()
    start_thread.join(5)
    cancel_thread.join(5)
    release_worker.set()

    assert start_result['response'].status_code == 200
    assert cancel_result['response'].status_code == 200
    durable = app_module.v19_read_job(project_id, job_id)
    assert durable['status'] == 'running'
    assert durable['phase'] == 'QUEUE'
    assert durable['cancel_requested'] is True


def test_durable_cancel_intent_blocks_a_late_start(client):
    project_id = _project(client)
    response = _selecting_job(client, project_id, 'cancel-before-start')
    response.raise_for_status()
    job_id = response.json()['id']

    import app as app_module
    job = app_module.v19_read_job(project_id, job_id)
    job['cancel_requested'] = True
    app_module.v19_write_job(project_id, job)

    rejected = client.post(
        f'/api/v19/projects/{project_id}/import/jobs/{job_id}/start', json={},
    )
    assert rejected.status_code == 409
    durable = app_module.v19_read_job(project_id, job_id)
    assert durable['status'] == 'selecting'
    assert durable['cancel_requested'] is True


def test_late_multipart_finalizer_cannot_overwrite_cancelled_terminal_state(client):
    project_id = _project(client)
    response = _selecting_job(client, project_id, 'late-finalizer')
    response.raise_for_status()
    job_id = response.json()['id']

    cancelled = client.post(f'/api/v19/projects/{project_id}/import/jobs/{job_id}/cancel')
    assert cancelled.status_code == 200
    assert cancelled.json()['status'] == 'cancelled'

    import app as app_module
    app_module._v19_finalize_multipart_upload(project_id, job_id)
    durable = app_module.v19_read_job(project_id, job_id)
    assert durable['status'] == 'cancelled'
    assert durable['phase'] == 'CANCELLED'
    assert durable['cleanup_status'] == 'complete'


def test_remaining_material_ingestion_effective_http_contract():
    import re
    import app as application
    from types import SimpleNamespace
    try:
        from fastapi.routing import iter_route_contexts
        contexts = list(iter_route_contexts(application.app.routes))
    except ImportError:
        contexts = [SimpleNamespace(path=r.path, original_route=r) for r in application.app.routes if hasattr(r, "path")]
    expected = [
        ('get', '/api/v61/projects/{project_id}/storage-sources/{source_id}/rescans/preflight', 'storage_rescan_preflight', None, 'storage_ingestion'),
        ('post', '/api/v61/projects/{project_id}/storage-sources/{source_id}/rescans', 'create_storage_rescan', None, 'storage_ingestion'),
        ('get', '/api/v61/projects/{project_id}/storage-rescans/{task_id}', 'get_storage_rescan', None, 'storage_ingestion'),
        ('post', '/api/v61/projects/{project_id}/storage-rescans/{task_id}/confirm', 'confirm_storage_rescan', 'StorageRescanConfirmReq', 'storage_ingestion'),
        ('post', '/api/v61/projects/{project_id}/storage-rescans/{task_id}/cancel', 'cancel_storage_rescan', None, 'storage_ingestion'),
        ('post', '/api/v61/projects/{project_id}/storage-imports/scan', 'create_storage_import_scan', 'StorageImportScanReq', 'storage_ingestion'),
        ('get', '/api/v61/projects/{project_id}/storage-imports/{task_id}', 'get_storage_import_scan', None, 'storage_ingestion'),
        ('post', '/api/v61/projects/{project_id}/storage-imports/{task_id}/confirm', 'confirm_storage_import', 'StorageImportConfirmReq', 'storage_ingestion'),
        ('get', '/api/v61/projects/{project_id}/label-review/{task_id}/classes/{class_id}/samples', 'label_review_samples_v61', None, 'storage_ingestion'),
        ('get', '/api/v61/projects/{project_id}/label-review/{task_id}/classes/{class_id}/sample-content', 'label_review_sample_content_v61', None, 'storage_ingestion'),
        ('post', '/api/projects/{project_id}/images', 'upload_images', None, 'material_ingestion'),
        ('get', '/api/v19/projects/{project_id}/import/jobs/{job_id}/unannotated', 'v19_unannotated_import_page', None, 'material_ingestion'),
        ('get', '/api/v19/projects/{project_id}/import/jobs/{job_id}/folders', 'v19_import_folders', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/jobs/{job_id}/retry-folder-classification', 'v19_retry_folder_classification', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/datasets/{dataset_id}/import/uploads', 'v19_create_multipart_upload', 'V19MultipartUploadReq', 'material_ingestion'),
        ('put', '/api/v19/projects/{project_id}/import/uploads/{upload_id}/parts/{part_number}', 'v19_upload_multipart_part', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/uploads/{upload_id}/pause', 'v19_pause_multipart_upload', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/uploads/{upload_id}/cancel', 'v19_cancel_multipart_upload', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/uploads/{upload_id}/complete', 'v19_complete_multipart_upload', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/datasets/{dataset_id}/import/jobs', 'v19_create_import_job', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/jobs/{job_id}/cancel', 'v19_cancel_import_job', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/jobs/{job_id}/stop', 'v19_stop_import_job', None, 'material_ingestion'),
        ('post', '/api/v19/projects/{project_id}/import/jobs/{job_id}/start', 'v19_start_import_job', 'V19ImportStartReq', 'material_ingestion'),
        ('get', '/api/v19/projects/{project_id}/import/jobs/{job_id}/classes/{class_id}/samples', 'v19_label_samples', None, 'material_ingestion'),
        ('get', '/api/v19/projects/{project_id}/import/jobs/{job_id}/classes/{class_id}/sample-content', 'v19_label_sample_content', None, 'material_ingestion'),
        ('get', '/api/v19/projects/{project_id}/import/jobs', 'v19_list_import_jobs', None, 'material_ingestion'),
        ('get', '/api/v19/projects/{project_id}/import/jobs/{job_id}', 'v19_get_import_job', None, 'material_ingestion'),
        ('delete', '/api/v19/projects/{project_id}/import/jobs', 'v19_clear_terminal_import_jobs', None, 'material_ingestion'),
        ('delete', '/api/v19/projects/{project_id}/import/jobs/{job_id}', 'v19_delete_import_job', None, 'material_ingestion'),
        ('get', '/api/v33/projects/{project_id}/video-tasks', 'v33_list_video_tasks', None, 'video_tasks'),
        ('get', '/api/v33/projects/{project_id}/video-tasks/{task_id}', 'v33_get_video_task', None, 'video_tasks'),
        ('post', '/api/v33/projects/{project_id}/video-tasks/{task_id}/stop', 'v33_stop_video_task', None, 'video_tasks'),
        ('post', '/api/v33/projects/{project_id}/video-tasks', 'v33_create_video_task', None, 'video_tasks'),
        ('post', '/api/v36/projects/{project_id}/datasets/{dataset_id}/source-import/scan', 'v36_scan_source_import', 'V36SourceImportScanReq', 'material_ingestion'),
        ('get', '/api/v36/projects/{project_id}/datasets/{dataset_id}/source-import/jobs', 'v36_list_source_import_jobs', None, 'material_ingestion'),
        ('post', '/api/v36/projects/{project_id}/datasets/{dataset_id}/source-import/jobs', 'v36_start_source_import_job', 'V36SourceImportStartReq', 'material_ingestion'),
        ('get', '/api/v55/projects/{project_id}/upload-batches/{batch_id}', 'v55_get_upload_batch', None, 'material_ingestion'),
        ('post', '/api/v55/projects/{project_id}/upload-batches/{batch_id}/decisions', 'v55_apply_upload_batch_decisions', 'V55UploadDecisionsReq', 'material_ingestion'),
        ('get', '/api/v64/projects/{project_id}/detection-batches', 'list_detection_batches', None, 'detection_batches'),
        ('get', '/api/v64/projects/{project_id}/detection-batches/{batch_id}', 'get_detection_batch', None, 'detection_batches'),
        ('post', '/api/v64/projects/{project_id}/detection-batches/{batch_id}/items/{item_index}/review', 'review_detection_batch_item', 'DetectionBatchReviewReq', 'detection_batches'),
        ('get', '/api/v52/projects/{project_id}/import/jobs/{job_id}/review', 'v52_import_review', None, 'material_ingestion'),
    ]
    schema = application.app.openapi()
    for method, path, name, payload, owner in expected:
        operation = schema["paths"][path][method]
        assert operation["operationId"] == re.sub(r"\W", "_", name + path) + "_" + method
        matches = [c.original_route for c in contexts if c.path == path and method.upper() in getattr(c.original_route, "methods", set())]
        assert len(matches) == 1
        assert matches[0].endpoint.__module__ == "platform_core." + owner + "_api"
        if payload:
            assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/" + payload
