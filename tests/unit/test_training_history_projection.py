import json
import sqlite3
from dataclasses import replace
from types import SimpleNamespace

import pytest

from platform_core.training_history_projection import TrainingHistoryProjection, successful_training_counts


def test_incremental_history_reads_only_changed_files_and_returns_copies(tmp_path):
    job = tmp_path / 'one' / 'job.json'
    job.parent.mkdir()
    job.write_text(json.dumps({'id': 'one', 'status': 'failed'}))
    reads = []
    def read(path):
        reads.append(path)
        return json.loads(path.read_text())
    projection = TrainingHistoryProjection()
    rows = projection.read(tmp_path, read)
    rows[0]['status'] = 'corrupted'
    assert projection.read(tmp_path, read)[0]['status'] == 'failed'
    assert len(reads) == 1
    job.write_text(json.dumps({'id': 'one', 'status': 'done', 'artifact_verified': True}))
    assert projection.read(tmp_path, read)[0]['status'] == 'done'
    assert len(reads) == 2
    job.unlink()
    assert projection.read(tmp_path, read) == []


def test_history_scan_discovers_new_jobs_and_skips_non_job_entries(tmp_path):
    (tmp_path/'readme.txt').write_text('not a job',encoding='utf-8')
    (tmp_path/'empty').mkdir()
    reads=[]
    def load(path):
        reads.append(path)
        return json.loads(path.read_text(encoding='utf-8'))
    projection=TrainingHistoryProjection()
    assert projection.read(tmp_path,load)==[]
    directory=tmp_path/'new-job';directory.mkdir()
    job=directory/'job.json';job.write_text('{"id":"new-job"}',encoding='utf-8')
    assert projection.read(tmp_path,load)==[{'id':'new-job'}]
    assert projection.read(tmp_path,load)==[{'id':'new-job'}]
    assert reads==[job], 'unchanged history JSON must use the original signature cache'
    job.unlink()
    assert projection.read(tmp_path,load)==[]


def test_counts_require_success_evidence_and_canonical_identity():
    rows = [
        {'id': 'ok', 'asset_algorithm_id': 'a', 'status': 'done', 'artifact_verified': True},
        {'id': 'shadow', 'task_id': 'ok', 'asset_algorithm_id': 'a', 'status': 'done', 'artifact_verified': True},
        {'id': 'failed', 'asset_algorithm_id': 'a', 'status': 'failed', 'artifact_verified': True},
        {'id': 'no-evidence', 'asset_algorithm_id': 'a', 'status': 'done'},
        {'id': 'running', 'asset_algorithm_id': 'a', 'status': 'running', 'artifact_verified': True},
        {'id': 'convert', 'asset_algorithm_id': 'a', 'status': 'done', 'kind': 'MODEL_CONVERSION', 'artifact_verified': True},
        {'id': 'other', 'asset_algorithm_id': 'b', 'status': 'finished', 'artifact_verified': True},
    ]
    assert successful_training_counts(rows) == {'a': 1, 'b': 1}


def test_durable_truth_overrides_legacy_and_retry_is_one_identity():
    rows = [{'id': 'one', 'asset_algorithm_id': 'a', 'status': 'done', 'artifact_verified': True}]
    assert successful_training_counts(rows, {'one': {'status': 'FAILED', 'kind': 'TRAINING'}}) == {}
    assert successful_training_counts(rows, {'one': {'status': 'SUCCEEDED', 'kind': 'TRAINING', 'result_ref': 'result.json'}}) == {'a': 1}
    assert successful_training_counts(rows, {'one': {'status': 'RUNNING', 'kind': 'TRAINING'}}) == {}


def test_count_has_no_history_page_limit():
    rows = [{'id': f'job-{i}', 'asset_algorithm_id': 'a', 'status': 'done', 'artifact_verified': True} for i in range(151)]
    assert successful_training_counts(rows) == {'a': 151}


def test_algorithm_totals_use_terminal_results_and_complete_train_only_usage(tmp_path):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from platform_core.conversion_management_api import create_conversion_management_router_5
    from platform_core.conversion_management_service import ConversionManagementService
    from platform_core.task_runtime import TaskKind, TaskRecord, TaskRepository, TaskStatus
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.training_material_usage import TrainingMaterialUsage

    repository = TaskRepository(tmp_path / 'tasks.sqlite3')
    artifacts = ArtifactStore(tmp_path / 'artifacts')
    usage = TrainingMaterialUsage(repository)
    usage.ensure_schema_ready()
    rows, durable = [], {}
    for identity, epochs, images in [('a1', 3, ['shared', 'one']), ('a2', 5, ['shared', 'two'])]:
        durable[identity] = replace(TaskRecord.new(identity, 'p', TaskKind.TRAINING, 'payload.json', 'cpu'),
            status=TaskStatus.SUCCEEDED, result_ref='result.json', attempt=2, retry_of=identity)
        rows.append(dict(id=identity, asset_algorithm_id='a', status='failed', completed_epochs=999,
                         training_attempts=[dict(generation=1, training_closed=True, active_seconds=11),
                                            dict(generation=2, training_closed=True, active_seconds=4)]))
        artifacts.atomic_write_json(identity, 'result.json', dict(
            completed_epochs=epochs, best_epoch=1, requested_epochs=20, snapshot_id=identity,
            counts=dict(train=len(images), validation=1, test=1)))
        with sqlite3.connect(repository.path) as db:
            db.executemany('''INSERT INTO training_material_usage
                (project_id,algorithm_id,task_id,snapshot_id,image_id,role,tokens_json,annotation_hash,evidence)
                VALUES (?,?,?,?,?,?,'[]','',2)''', [
                ('p', 'a', identity, identity, image_id, role)
                for role, ids in [('train', images), ('validation', ['val']), ('test', ['test'])]
                for image_id in ids
            ])
    rows += [dict(rows[0], id='shadow', task_id='a1'), dict(id='external', project_id='other',
             asset_algorithm_id='a', status='done', artifact_verified=True)]
    rows.append(dict(id='f', asset_algorithm_id='a', status='done', artifact_verified=True))
    durable['f'] = replace(durable['a1'], task_id='f', status=TaskStatus.FAILED, result_ref=None)
    durable['another'] = replace(durable['a1'], task_id='another')
    artifacts.atomic_write_json('another', 'payload.json', {'asset_algorithm_id':'b'})

    def authorize(project_id):
        if project_id != 'p':
            raise HTTPException(404)

    service = ConversionManagementService(SimpleNamespace(
        _authorize_business_file_project=authorize,
        algorithm_presentation_store=lambda _: SimpleNamespace(asset_algorithm_basic=lambda aid: {'id':aid}),
        training_history_context=lambda _project_id, **_: (rows, repository, durable),
        shared_task_artifacts=lambda: artifacts,
    ))
    app = FastAPI()
    app.include_router(create_conversion_management_router_5(lambda: service))
    path = '/api/v42/projects/p/algorithms/a/training-totals'
    with TestClient(app) as client:
        assert client.get(path.replace('/p/', '/other/')).status_code == 404
        assert client.get(path).json() == dict(project_id='p', algorithm_id='a', successful_training_count=2,
            total_epochs=8, training_material_count=4, unique_training_material_count=3, training_time_seconds=30)
        with sqlite3.connect(repository.path) as db:
            db.execute("UPDATE training_material_usage SET evidence=1 WHERE task_id='a2' AND image_id='shared' AND role='train'")
        totals = client.get(path).json()
        assert totals['training_material_count'] is None and totals['unique_training_material_count'] is None
        assert totals['total_epochs'] == 8
        (tmp_path/'artifacts'/'a2'/'result.json').unlink()
        totals = client.get(path).json()
        assert totals['total_epochs'] is None and totals['successful_training_count'] == 2
        rows.append(dict(id='legacy', asset_algorithm_id='a', status='done'))
        assert client.get(path).json()['successful_training_count'] is None


@pytest.mark.parametrize('status', ['QUEUED', 'PENDING', 'WAITING_RESOURCE', 'PREPARING', 'STARTING', 'RUNNING', 'PAUSED', 'RESUMING', 'FAILED', 'CANCELLED', 'STOPPED', 'BLOCKED', ''])
def test_non_success_states_never_count_even_with_model_evidence(status):
    assert successful_training_counts([{'id': 'one', 'asset_algorithm_id': 'a', 'status': status, 'artifact_verified': True}]) == {}
