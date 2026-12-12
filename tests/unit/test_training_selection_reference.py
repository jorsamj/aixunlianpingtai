import pytest
from platform_core.training_selection_reference import freeze_selection,read_selection


def test_distinct_requests_cannot_admit_against_the_same_quota_snapshot(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from uuid import uuid4
    from platform_core import training_selection_reference as refs

    monkeypatch.setenv('MC_TRAIN_SELECTION_MAX_REFERENCES', '1')
    first_counted, second_started, second_counted = Event(), Event(), Event()
    count_quota = refs._draft_quota_count

    def pause_first_after_count(*args, **kwargs):
        count = count_quota(*args, **kwargs)
        if first_counted.is_set():
            second_counted.set()
        else:
            first_counted.set()
            assert second_started.wait(5)
            second_counted.wait(1)
        return count

    monkeypatch.setattr(refs, '_draft_quota_count', pause_first_after_count)

    context = {'project_id': 'p'}
    requests = {member: str(uuid4()) for member in ('first', 'second')}

    def freeze(member):
        if member == 'second':
            second_started.set()
        return freeze_selection(tmp_path, context, [member], request_id=requests[member])

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(freeze, 'first')
        assert first_counted.wait(5)
        second = executor.submit(freeze, 'second')
        receipt = first.result()
        with pytest.raises(ValueError, match='配额|冻结选择正在发布，请用原请求重试'):
            second.result()
    root = tmp_path / 'task_runtime' / 'artifacts'
    assert sorted(path.name for path in root.glob('trainselection_*')) == [receipt['selection_ref']]
    assert not list(root.glob('.selection-stage-*'))
    assert read_selection(tmp_path, receipt['selection_ref'], context) == ['first']
    assert freeze('first') == receipt
    with pytest.raises(ValueError, match='配额'):
        freeze('second')
    assert sorted(path.name for path in root.glob('trainselection_*')) == [receipt['selection_ref']]
    assert not list(root.glob('.selection-stage-*'))
    assert count_quota(tmp_path, root, 'p') == 1

def test_large_selection_is_server_only_and_bound_to_identity(tmp_path):
    context={'project_id':'p','algorithm_id':'a','role':'train','history_policy':'include_history','revisions':[1,2,3,4,5],'contract':'x'}
    receipt=freeze_selection(tmp_path,context,(str(i) for i in range(50001)))
    assert receipt['count']==50001 and 'image_ids' not in receipt
    assert len(read_selection(tmp_path,receipt['selection_ref'],context))==50001
    for key,value in [('project_id','other'),('algorithm_id','b'),('role','test'),('revisions',[2,2,3,4,5]),('contract','changed')]:
        with pytest.raises(ValueError):read_selection(tmp_path,receipt['selection_ref'],{**context,key:value})
    with pytest.raises(ValueError):read_selection(tmp_path,'../../other',context)


def test_freeze_retry_reuses_original_intent_and_failure_removes_partial_database(tmp_path):
    import uuid
    context={'project_id':'p'}
    request_id=str(uuid.uuid4())
    first=freeze_selection(tmp_path,context,['a','b'],request_id=request_id,request_scope='same')
    replay=freeze_selection(tmp_path,context,(_ for _ in () if False),request_id=request_id,request_scope='same')
    assert replay==first
    with pytest.raises(ValueError):freeze_selection(tmp_path,context,['c'],request_id=request_id,request_scope='changed')
    def broken():
        yield 'a'
        raise ValueError('isolated failure')
    before=set((tmp_path/'task_runtime'/'artifacts').glob('trainselection_*/selection.sqlite3'))
    with pytest.raises(ValueError):freeze_selection(tmp_path,context,broken())
    assert set((tmp_path/'task_runtime'/'artifacts').glob('trainselection_*/selection.sqlite3'))==before


def test_manifest_row_bound_rejects_and_cleans_only_failed_manifest(tmp_path,monkeypatch):
    import platform_core.training_selection_reference as refs
    monkeypatch.setattr(refs,'MAX_FROZEN_SELECTION_IDS',2)
    with pytest.raises(ValueError):refs.freeze_selection(tmp_path,{'project_id':'p'},['a','b','c'])
    assert not list((tmp_path/'task_runtime'/'artifacts').glob('trainselection_*/selection.sqlite3'))


def test_submitted_ref_releases_draft_quota_and_unused_expiry_is_explicit(tmp_path,monkeypatch):
    import platform_core.training_selection_reference as refs
    monkeypatch.setenv('MC_TRAIN_SELECTION_MAX_REFERENCES','1')
    first=refs.freeze_selection(tmp_path,{'project_id':'p'},['a'])
    refs.mark_selection_submitted(tmp_path,first['selection_ref'],'task1')
    refs.mark_selection_submitted(tmp_path,first['selection_ref'],'failed-task')
    refs.release_unpersisted_selection_claim(tmp_path,first['selection_ref'],'failed-task')
    second=refs.freeze_selection(tmp_path,{'project_id':'p'},['b'])
    now=refs.time.time()
    monkeypatch.setattr(refs.time,'time',lambda:now+90000)
    assert refs.read_selection(tmp_path,first['selection_ref'],{'project_id':'p'})==['a']
    with pytest.raises(ValueError,match='过期'):refs.read_selection(tmp_path,second['selection_ref'],{'project_id':'p'})
    third=refs.freeze_selection(tmp_path,{'project_id':'p'},['c'])
    assert third['selection_ref']!=second['selection_ref']


@pytest.mark.parametrize("size", [20_000, 30_000])
def test_streaming_frozen_20k_ids_keep_digest_retry_and_worker_identity(tmp_path, monkeypatch, size):
    """Large frozen selections remain immutable and Worker-verified after streaming inserts."""
    import hashlib
    import json
    import sqlite3
    import uuid
    from platform_core import training_selection_reference as refs

    context = {'project_id': 'project-scale', 'algorithm_id': 'algorithm-scale',
        'role': 'train', 'history_policy': 'include_history', 'revisions': [1, 2, 3, 4, 5],
        'contract': 'contract-scale'}
    ids = [f'image-{i:06d}' for i in range(size)]
    request_id = str(uuid.uuid4())
    # Duplicate IDs cannot inflate the frozen count or change the ordered digest.
    items = (image_id for image_id in [*reversed(ids), *ids[:500]])
    receipt = refs.freeze_selection(tmp_path, context, items, request_id=request_id,
        request_scope='selected-all')
    assert receipt['count'] == size
    assert set(receipt) == {'selection_ref', 'count'}
    manifest = refs._path(tmp_path, receipt['selection_ref'])
    with sqlite3.connect(manifest) as db:
        recorded = json.loads(db.execute(
            "SELECT value FROM meta WHERE key='training_selection'").fetchone()[0])
        assert db.execute('SELECT COUNT(*) FROM selection').fetchone()[0] == len(ids)
        assert db.execute("SELECT value FROM meta WHERE key='frozen'").fetchone()[0] == '1'
    expected_digest = hashlib.sha256(''.join(image_id + '\0' for image_id in ids).encode()).hexdigest()
    assert recorded['sha256'] == expected_digest
    assert recorded['count'] == size
    assert refs.read_selection(tmp_path, receipt['selection_ref'], context) == ids

    # Replaying the same scope must not consume/rewrite the original selection.
    def do_not_consume():
        raise AssertionError('idempotent freeze must not iterate replacement IDs')
        yield 'other'
    retry = refs.freeze_selection(tmp_path, context, do_not_consume(),
        request_id=request_id, request_scope='selected-all')
    assert retry == receipt

    payload = {'train_selection_ref': receipt['selection_ref'], 'train_image_ids': ids}
    monkeypatch.setattr(refs, 'selection_context', lambda *args, **kwargs: context)
    refs.validate_payload_references(tmp_path, 'project-scale', payload)
    with pytest.raises(ValueError, match='不一致'):
        refs.validate_payload_references(tmp_path, 'project-scale',
            {**payload, 'train_image_ids': ids[:-1]})
    with pytest.raises(ValueError, match='不一致'):
        refs.validate_payload_references(tmp_path, 'project-scale',
            {**payload, 'train_image_ids': [*ids[:-1], 'outside']})


def test_streaming_selection_rejects_late_invalid_identity_without_leaking_manifest(tmp_path):
    from platform_core import training_selection_reference as refs
    def invalid_after_many():
        for i in range(2500):
            yield f'image-{i}'
        yield ' '  # A late failure must roll back every inserted identity.
    with pytest.raises(ValueError, match='invalid selection identity'):
        refs.freeze_selection(tmp_path, {'project_id': 'project-scale'}, invalid_after_many())
    assert not list((tmp_path/'task_runtime'/'artifacts').glob(
        'trainselection_*/selection.sqlite3'))


def test_quota_scan_stops_after_sufficient_active_references_without_changing_cleanup(tmp_path, monkeypatch):
    """A quota rejection should not open every unrelated selection database."""
    import platform_core.training_selection_reference as refs
    root = tmp_path / 'task_runtime' / 'artifacts'
    references = [refs.freeze_selection(tmp_path, {'project_id':'p'}, [f'image-{n}'])
                  for n in range(8)]
    real_path = refs._path
    inspected = []
    def tracked_path(data_dir, reference):
        inspected.append(reference)
        return real_path(data_dir, reference)
    monkeypatch.setattr(refs, '_path', tracked_path)
    assert refs._draft_quota_count(tmp_path, root, 'p', stop_at=3) == 3
    assert len(inspected) == 3
    inspected.clear()
    assert refs._draft_quota_count(tmp_path, root, 'p') == 8
    assert len(inspected) == 8

    # Submitted selections stay immutable and do not consume draft quota.
    monkeypatch.setattr(refs, '_path', real_path)
    refs.mark_selection_submitted(tmp_path, references[0]['selection_ref'], 'parent-task')
    old_time = refs.time.time()
    monkeypatch.setattr(refs.time, 'time', lambda: old_time + 90000)
    assert refs._draft_quota_count(tmp_path, root, 'p', stop_at=2) == 0
    assert refs.read_selection(tmp_path, references[0]['selection_ref'], {'project_id':'p'}) == ['image-0']
    with pytest.raises(ValueError, match='过期'):
        refs.read_selection(tmp_path, references[1]['selection_ref'], {'project_id':'p'})


def test_real_context_training_and_test_frozen_references_reach_worker_validation(tmp_path):
    """Use actual material/GT/history revisions through creation and Worker guards."""
    from platform_core.material_repository import MaterialRepository
    from platform_core.training_selection_reference import (selection_context,
        freeze_selection, mark_selection_submitted, validate_payload_references)
    project_id = 'ref-integrity-project'
    data_dir = tmp_path / 'data'
    repo = MaterialRepository(data_dir / 'projects' / project_id)
    repo.upsert_many([{'id':f'img-{i:05d}', 'filename':f'{i:05d}.jpg',
        'processing_status':'processed', 'content_sha256':f'{i+1:064x}'}
        for i in range(1200)])
    train_ids = [f'img-{i:05d}' for i in range(1000)]
    test_ids = [f'img-{i:05d}' for i in range(1000, 1200)]
    payload = {'algorithm_asset_id':'algorithm-1','base_version_id':'version-1',
        'framework':'ultralytics','history_policy':'include_history',
        'train_labels': [], 'train_image_ids':train_ids,'test_image_ids':test_ids}
    train_ref = freeze_selection(data_dir, selection_context(data_dir, project_id, payload, 'train'), train_ids)
    test_ref = freeze_selection(data_dir, selection_context(data_dir, project_id, payload, 'test'), test_ids)
    assert train_ref['count'] == 1000 and test_ref['count'] == 200
    # User selects the effective label after freezing unfiltered material IDs.
    submitted = {**payload, 'train_labels':['person'],
        'train_selection_ref':train_ref['selection_ref'],
        'test_selection_ref':test_ref['selection_ref']}
    mark_selection_submitted(data_dir, train_ref['selection_ref'], 'training-parent-1')
    mark_selection_submitted(data_dir, test_ref['selection_ref'], 'training-parent-1')
    validate_payload_references(data_dir, project_id, submitted)
    with pytest.raises(ValueError, match='不一致'):
        validate_payload_references(data_dir, project_id,
            {**submitted, 'test_image_ids':test_ids[:-1]})
    with pytest.raises(ValueError, match='不一致'):
        validate_payload_references(data_dir, project_id,
            {**submitted, 'train_image_ids':[train_ids[0], *train_ids[1:-1]]})
    # Revision fencing still rejects a stale frozen selection at Worker time.
    repo.patch({train_ids[0]: {'filename':'revised.jpg'}})
    with pytest.raises(ValueError, match='已更新'):
        validate_payload_references(data_dir, project_id, submitted)
