import sqlite3
import pytest
from platform_core.material_repository import MaterialRepository
from platform_core.negative_pool import NegativePool, NegativePoolAnnotationConflict


def test_member_receipt_replay_cas_and_scope(tmp_path):
    _, pool = setup(tmp_path)
    packet = dict(algorithm_id='a', expected_revision='0', operation_id='member-test')
    result = pool.members(['0'], **packet)
    assert result['added'] == 1
    assert result['negative_pool_revision'] == '1'
    assert pool.members(['0'], **packet) == result
    assert pool.revision() == '1'
    assert pool.member_operation('member-test', algorithm_id='a') == result
    with pytest.raises(ValueError):
        pool.member_operation('member-test', algorithm_id='b')
    with pytest.raises(ValueError):
        pool.members(['1'], **packet)
    with pytest.raises(ValueError):
        pool.members(['1'], algorithm_id='a', expected_revision='0', operation_id='stale')
    assert pool.member_operation('stale', algorithm_id='a') is None
    assert pool.revision() == '1'
    with pytest.raises(ValueError):
        pool.members(['missing'], algorithm_id='a', expected_revision='1', operation_id='failed')
    assert pool.member_operation('failed', algorithm_id='a') is None
    removed = pool.members(['0', '1'], action='remove', algorithm_id='a', expected_revision='1', operation_id='remove')
    assert (removed['removed'], removed['already_absent']) == (1, 1)
    assert pool.members(['0', '1'], action='remove', algorithm_id='a', expected_revision='1', operation_id='remove') == removed
    assert pool.revision() == '2'


def test_public_member_receipt_classification_and_safe_historical_removal(tmp_path):
    repo, pool = setup(tmp_path)
    category = pool.category(name='reflection')['id']
    packet = dict(operation_kind='negative_pool.members.v2', operation_id='public-add',
                  expected_revision=pool.revision(), project_id='p')
    receipt = pool.members(['0','1'], category_ids=[category], **packet)
    assert receipt['added'] == 2
    assert pool.member_operation('public-add', algorithm_id='', project_id='p') == receipt
    assert pool.members(['1','0'], category_ids=[category], **packet) == receipt
    with pytest.raises(ValueError):
        pool.members(['0','1'], **packet)
    with pytest.raises(ValueError):
        pool.member_operation('public-add', algorithm_id='', project_id='foreign')
    assert pool.query(category_ids=[category])['total'] == 2
    pool.members(['0'], algorithm_id='historical-algorithm')
    current = {**packet, 'operation_id':'public-remove','expected_revision':pool.revision()}
    # A legacy algorithm association is provenance, not an exclusive claim: the
    # project owner can always take the material out of the public pool.
    removed = pool.members(['0','1'], action='remove', **current)
    assert removed['removed'] == 2
    assert removed['removed_algorithm_links'] == 1
    assert pool.candidate_ids() == []
    assert pool.candidate_ids(algorithm_id='historical-algorithm') == []
    # Category management never resurrects a removed member.
    with pytest.raises(ValueError, match='negative pool'):
        pool.members(['1'], categories_only=True, action='set',
            **{**current, 'operation_id':'public-category', 'expected_revision':pool.revision()})
    assert pool.query(category_ids=[category])['total'] == 0


def test_filtered_removal_plan_freezes_real_members_and_exclusions(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core import negative_pool
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.negative_pool_api import create_negative_pool_router

    repo, pool = setup(tmp_path)
    category = pool.category(name='background')['id']
    pool.members(['0', '1', '2'], category_ids=[category], algorithm_id='prior-algorithm')
    pool.members(['3'])
    annotations = AnnotationRepository(tmp_path)
    annotations.upsert('0', [], annotation_state='confirmed_empty', annotation_scope=['person'])
    original_gt = annotations.get('0')
    base = '/api/v61/projects/demo/negative-pool/members/filtered-removal'

    def preview_payload(excluded=()):
        return {'filters':{'query':'photo', 'category_ids':[category]}, 'excluded_image_ids':list(excluded),
                'revisions':{'material_revision':repo.current_revision(), 'annotation_revision':annotations.current_revision(),
                             'negative_pool_revision':pool.revision()}}

    app = FastAPI()
    app.include_router(create_negative_pool_router(lambda _: repo, lambda _: {}, lambda _, row: row,
        category_actor=lambda request, _: request.headers['x-test-actor']))
    monkeypatch.setattr(negative_pool, '_MEMBER_OPERATION_LIMIT', 2)
    with TestClient(app, headers={'x-test-actor':'reviewer'}) as client:
        over_limit = client.post(base+'/preview', json=preview_payload())
        assert over_limit.status_code == 400 and '命中 3 张' in over_limit.json()['detail']
        response = client.post(base+'/preview', json=preview_payload(['1']))
        assert response.status_code == 200, response.text
        plan = response.json()
        assert plan['selected_count'] == 2 and 'image_ids' not in plan
        packet = {key:plan[key] for key in ('plan_id', 'confirmation_credential', 'selection_digest')}
        assert client.post(base+'/confirm', json=packet).status_code == 422
        confirmed = {**packet, 'confirmed':True}
        assert client.post(base+'/confirm', json=confirmed, headers={'x-test-actor':'other'}).status_code == 404
        assert client.post(base+'/status', json={**packet, 'confirmation_credential':'x'*43}).status_code == 404
        assert client.post(base+'/confirm', json={**confirmed, 'selection_digest':'0'*64}).status_code == 404
        assert client.post(base+'/status', json=packet).json()['state'] == 'UNCONFIRMED'
        annotations.upsert('2', [], annotation_state='confirmed_empty', annotation_scope=['person'])
        assert client.post(base+'/confirm', json=confirmed).status_code == 409
        assert pool.scoped_member_ids(['0','1','2','3'], scope='project') == {'0','1','2','3'}
        fresh = client.post(base+'/preview', json=preview_payload(['1'])).json()
        confirmed = {**{key:fresh[key] for key in packet}, 'confirmed':True}
        original_members = NegativePool.members

        def change_material_before_commit(owner, *args, **kwargs):
            repo.patch({'2': {'filename':'other.jpg'}})
            return original_members(owner, *args, **kwargs)

        with monkeypatch.context() as during_commit:
            during_commit.setattr(NegativePool, 'members', change_material_before_commit)
            assert client.post(base+'/confirm', json=confirmed).status_code == 409
        assert pool.scoped_member_ids(['0','1','2','3'], scope='project') == {'0','1','2','3'}
        repo.patch({'2': {'filename':'photo2.jpg'}})
        fresh = client.post(base+'/preview', json=preview_payload(['1'])).json()
        confirmed = {**{key:fresh[key] for key in packet}, 'confirmed':True}
        result = client.post(base+'/confirm', json=confirmed)
        assert result.status_code == 200 and result.json()['removed'] == 2, result.text
        revision = pool.revision()
        assert client.post(base+'/status', json=confirmed).json() == result.json()
        assert client.post(base+'/confirm', json=confirmed).json() == result.json()
        assert pool.revision() == revision

    assert pool.scoped_member_ids(['0','1','2','3'], scope='project') == {'1','3'}
    assert pool.scoped_member_ids(['0','1','2','3'], scope='algorithm', algorithm_id='prior-algorithm') == {'1'}
    assert annotations.get('0') == original_gt
    assert repo.get('0')['object_key'] == 'uploads/0.jpg'


@pytest.mark.parametrize('options', [
    {'operation_id':'one'}, {'expected_revision':'0'},
    {'operation_id':'one','expected_revision':'0','algorithm_id':''},
    {'operation_id':'one','expected_revision':'0','category_ids':['c']},
])
def test_member_receipt_rejects_incomplete_or_classification_packet(tmp_path, options):
    _, pool = setup(tmp_path)
    with pytest.raises(ValueError):
        pool.members(['0'], **options)
    assert pool.revision() == '0'


def test_member_receipt_api_authorization_scope_and_recovery(tmp_path):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from platform_core.negative_pool_api import create_negative_pool_router
    from platform_core.algorithms import create_algorithm
    repo, pool = setup(tmp_path)
    path = repo.project_path/'algorithms.json'
    a = create_algorithm(path, {'name':'A'}, '2026-11-17T00:00:00Z')['id']
    b = create_algorithm(path, {'name':'B'}, '2026-11-17T00:00:00Z')['id']
    def authorize(project_id):
        if project_id != 'p':
            raise HTTPException(403, 'forbidden')
        return {}
    app = FastAPI()
    app.include_router(create_negative_pool_router(lambda _:repo, authorize, lambda _,row:row))
    with TestClient(app) as client:
        base = '/api/v61/projects/p/negative-pool'
        assert client.get(base+'/operations/op', params={'algorithm_id':a}).status_code == 404
        packet = dict(image_ids=['0'], algorithm_id=a, expected_revision='0', operation_id='op')
        response = client.post(base+'/members', json=packet)
        assert response.status_code == 200
        receipt = response.json()
        assert receipt['project_id'] == 'p'
        assert receipt['added'] == 1
        assert client.post(base+'/members', json=packet).json() == receipt
        assert client.get(base+'/operations/op', params={'algorithm_id':a}).json() == receipt
        assert client.get(base+'/operations/op', params={'algorithm_id':b}).status_code == 404
        assert client.get(base+'/operations/op').status_code == 400
        assert client.get('/api/v61/projects/denied/negative-pool/operations/op', params={'algorithm_id':a}).status_code == 403
        assert client.post(base+'/members', json={**packet, 'image_ids':['1']}).status_code == 409
        assert client.post(base+'/members', json={**packet, 'operation_id':'stale'}).status_code == 409
        assert client.get(base+'/operations/stale', params={'algorithm_id':a}).status_code == 404
        assert client.post(base+'/members', json={**packet, 'operation_id':None}).status_code == 400
        assert pool.revision() == '1'
        project_packet = dict(image_ids=['1'], operation_kind='negative_pool.members.v2',
                              expected_revision='1', operation_id='public')
        response = client.post(base+'/members', json=project_packet)
        assert response.status_code == 200, response.text
        assert client.get(base+'/operations/public', params={'operation_kind':project_packet['operation_kind']}).json() == response.json()
        assert client.get(base+'/operations/public', params={'algorithm_id':a}).status_code == 404


def test_member_receipt_atomic_rollback_and_concurrent_replay(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    repo, pool = setup(tmp_path)
    pool.members(['2'])
    with repo._connect() as db:
        db.execute("CREATE TRIGGER reject_receipt BEFORE INSERT ON negative_pool_algorithm_members WHEN NEW.material_id='1' BEGIN SELECT RAISE(ABORT, 'injected failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        pool.members(['0','1'], algorithm_id='a', expected_revision='1', operation_id='failed')
    assert pool.member_operation('failed', algorithm_id='a') is None
    assert pool.candidate_ids(algorithm_id='a') == []
    assert pool.revision() == '1'
    packet = dict(algorithm_id='a', expected_revision='1', operation_id='parallel')
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(pool.members, ['0'], **packet) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]
    assert results[0] == results[1]
    assert results[0]['added'] == 1
    assert pool.revision() == '2'


def test_pool_reader_view_does_not_expose_raw_paths_and_is_bounded(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.negative_pool_api import create_negative_pool_router
    repo, pool = setup(tmp_path)
    pool.members(['0'])
    app = FastAPI()
    app.include_router(create_negative_pool_router(lambda _:repo, lambda _: {}, lambda _,row:{**row, 'local_path':'SECRET_PATH'},
        usage_for_page=lambda _,rows:{'0':{'state':'used','local_path':'SECRET_USAGE','current_algorithm_trained':True}}))
    with TestClient(app) as client:
        base = '/api/v61/projects/p/negative-pool'
        assert client.get(base).json()['items'][0]['local_path'] == 'SECRET_PATH'
        response = client.get(base, params={'reader_view':'true'})
        assert response.status_code == 200
        assert 'SECRET' not in response.text
        row = response.json()['items'][0]
        assert row['negative_pool']['training_usage'] == {'state':'used','current_algorithm_trained':True}
        assert row['content_url'].startswith('/api/v61/projects/p/materials/')
        assert client.get(base, params={'reader_view':'true','page_size':121}).status_code == 400


def test_opt_in_member_counts_preserve_legacy_and_scope(tmp_path):
    repo, pool = setup(tmp_path)
    assert pool.members(['0']) == {'affected': 1}
    assert pool.members(['0']) == {'affected': 1}
    assert pool.members(['0', '1'], algorithm_id='a', report_counts=True) == {
        'affected': 2, 'added': 2, 'already_present': 0}
    assert pool.members(['0', '1'], algorithm_id='a', report_counts=True) == {
        'affected': 2, 'added': 0, 'already_present': 2}
    assert pool.members(['0'], algorithm_id='b', report_counts=True)['added'] == 1
    assert pool.members(['0', '2'], action='remove', algorithm_id='a', report_counts=True) == {
        'affected': 1, 'already_absent': 1, 'algorithm_id': 'a', 'removed': 1}
    assert pool.members(['3'], action='remove', report_counts=True) == {
        'affected': 1, 'removed': 0, 'already_absent': 1}


@pytest.mark.parametrize('key', ['report_counts', 'require_empty_gt', 'clear_annotations'])
@pytest.mark.parametrize('value', ['false', 1, None, []])
def test_member_options_require_boolean(tmp_path, key, value):
    _, pool = setup(tmp_path)
    with pytest.raises(ValueError, match='boolean'):
        pool.members(['0'], **{key: value})


def test_strict_members_batch_gt_check_preserves_legacy_gt(tmp_path, monkeypatch):
    from platform_core.annotation_repository import AnnotationRepository
    repo, pool = setup(tmp_path)
    annotations = AnnotationRepository(tmp_path)
    before = annotations.upsert('1', [{'id':'box','label':'person','x1':1,'y1':1,'x2':8,'y2':8}], annotation_state='annotated')
    calls = []
    original = AnnotationRepository.get_many
    def read(self, ids):
        calls.append(list(ids))
        return original(self, ids)
    monkeypatch.setattr(AnnotationRepository, 'get_many', read)
    with pytest.raises(ValueError, match='1'):
        pool.members(['0','1'], require_empty_gt=True, report_counts=True)
    assert calls == [['0','1']]
    assert pool.query()['total'] == 0
    assert annotations.get('1') == before
    # A plain add may not silently keep current GT: the public pool is a
    # background source and needs the explicit transfer confirmation.
    with pytest.raises(NegativePoolAnnotationConflict):
        pool.members(['1'])
    assert annotations.get('1') == before
    versions = pool.annotation_conflicts(['1'])['annotation_versions']
    transferred = pool.members(['1'], clear_annotations=True,
                               annotation_versions=versions, report_counts=True)
    assert transferred['cleared_annotations'] == 1
    cleared = annotations.get('1')
    assert cleared['boxes'] == []
    assert cleared['annotation_state'] == 'confirmed_empty'
    assert cleared['version'] == before['version'] + 1
    calls.clear()
    with pytest.raises(ValueError, match='200'):
        pool.members([str(i) for i in range(201)], require_empty_gt=True)
    assert calls == []
    with pytest.raises(ValueError, match='add'):
        pool.members(['0'], action='remove', require_empty_gt=True)


def test_strict_members_keeps_lifecycle_fence_through_commit(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from platform_core.annotation_repository import AnnotationRepository
    repo, pool = setup(tmp_path)
    annotations = AnnotationRepository(tmp_path)
    annotations.upsert('0', [], annotation_state='unannotated')
    checked, writing, finished = threading.Event(), threading.Event(), threading.Event()
    original = pool._mutate
    def commit(operation, **kwargs):
        checked.set()
        assert writing.wait(5)
        assert not finished.wait(.1), 'formal writer passed the GT/member lifecycle fence'
        return original(operation, **kwargs)
    monkeypatch.setattr(pool, '_mutate', commit)
    def writer():
        assert checked.wait(5)
        writing.set()
        AnnotationRepository(tmp_path).upsert('0', [{'id':'b','label':'person','x1':1,'y1':1,'x2':8,'y2':8}], annotation_state='annotated')
        finished.set()
    with ThreadPoolExecutor(max_workers=2) as executor:
        future = executor.submit(writer)
        assert pool.members(['0'], require_empty_gt=True) == {'affected':1}
        future.result(timeout=10)
    assert finished.is_set()
    assert pool.query()['total'] == 1


def test_member_api_opt_ins_are_strict_and_default_stays_identical(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.negative_pool_api import create_negative_pool_router
    repo, pool = setup(tmp_path)
    app = FastAPI()
    app.include_router(create_negative_pool_router(lambda _:repo, lambda _:{}, lambda _,row:row))
    with TestClient(app) as client:
        url='/api/v61/projects/test/negative-pool/members'
        assert client.post(url,json={'image_ids':['0']}).json() == {'affected':1}
        assert client.post(url,json={'image_ids':['0'],'report_counts':True,'require_empty_gt':True}).json() == {'affected':1,'added':0,'already_present':1}
        for key in ('report_counts','require_empty_gt'):
            assert client.post(url,json={'image_ids':['0'],key:'false'}).status_code == 400


def test_strict_200_uses_one_gt_batch_and_preserves_qualification(tmp_path, monkeypatch):
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.negative_pool import negative_pool_qualification
    repo, pool = setup(tmp_path)
    rows=[{'id':str(i),'filename':f'{i}.jpg','object_key':f'uploads/{i}.jpg','labels':[]} for i in range(200)]
    repo.upsert_many(rows)
    annotations=AnnotationRepository(tmp_path)
    annotations.upsert('0',[],annotation_state='unannotated')
    before=annotations.get('0')
    qualification=negative_pool_qualification(repo,[repo.get('0')],['person'])
    calls=[]
    original=AnnotationRepository.get_many
    def read(self, ids):
        calls.append(len(ids));return original(self,ids)
    monkeypatch.setattr(AnnotationRepository,'get_many',read)
    assert pool.members([str(i) for i in range(200)],report_counts=True,require_empty_gt=True)['added']==200
    assert calls==[200]
    assert annotations.get('0')==before
    assert negative_pool_qualification(repo,[repo.get('0')],['person'])==qualification


def setup(tmp_path):
    repo=MaterialRepository(tmp_path)
    repo.upsert_many([{'id':str(i),'filename':f'photo{i}.jpg','object_key':f'uploads/{i}.jpg','labels':['person'] if i % 2 else [],'created_at':'2026-10-28T00:00:00+00:00'} for i in range(4)])
    return repo,NegativePool(repo)


def test_read_does_not_initialize_optional_tables(tmp_path):
    repo,pool=setup(tmp_path)
    assert pool.query()['items']==[]
    assert pool.categories()==[]
    with sqlite3.connect(repo.path) as db:
        assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'negative_pool_%'").fetchone()[0]==0


def test_restore_pending_batch_keeps_members_and_archives_confirmed_versions(tmp_path):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.negative_pool_api import create_negative_pool_router

    repo, pool = setup(tmp_path)
    repo.patch({'0': {'content_sha256': 'a'*64}, '1': {'content_sha256': 'b'*64}})
    pool.members(['0', '1', '2'])
    annotations = AnnotationRepository(tmp_path)
    annotations.upsert('0', [], annotation_state='confirmed_empty', annotation_scope=['person'])
    box = {'id':'box','label':'person','x1':1,'y1':1,'x2':8,'y2':8}
    annotations.upsert('1', [box], annotation_state='annotated')
    pool_revision = pool.revision()
    base = '/api/v61/projects/demo/negative-pool/annotations/restore-pending'

    def actor(request, _):
        if request.headers.get('x-test-session') != 'present':
            raise HTTPException(401)
        return 'isolated-test-actor'

    app = FastAPI()
    app.include_router(create_negative_pool_router(lambda _: repo, lambda _: {}, lambda _, row: row, category_actor=actor))
    with TestClient(app) as client:
        request = {'image_ids':['0', '1', '2'], 'expected_revision':pool_revision}
        assert client.post(base+'/preflight', json=request).status_code == 401
        client.headers['x-test-session'] = 'present'
        preview = client.post(base+'/preflight', json=request)
        assert preview.status_code == 200, preview.text
        assert preview.json()['already_pending'] == 1
        assert [item['box_count'] for item in preview.json()['items']] == [0, 1]
        packet = {**request, 'items':preview.json()['items'], 'operation_id':'a'*32, 'confirmed':True}
        assert client.post(base, json={**packet, 'confirmed':False}).status_code == 422
        annotations.upsert('1', [{**box, 'x2':9}], annotation_state='annotated')
        assert client.post(base, json=packet).status_code == 409
        assert annotations.get('0')['annotation_state'] == 'confirmed_empty'
        assert client.post(base+'/preflight', json={**request, 'image_ids':['3']}).status_code == 409
        current = client.post(base+'/preflight', json=request).json()['items']
        expected_versions = {item['image_id']:item['version']+1 for item in current}
        packet.update(items=current, operation_id='b'*32)
        result = client.post(base, json=packet)
        assert result.status_code == 200, result.text
        assert {row['image_id']:row['version'] for row in result.json()['restored']} == expected_versions
        assert client.post(base, json=packet).status_code == 409
        readback = client.post(base+'/status', json={'image_ids':['0', '1']}).json()['items']
        assert {row['image_id']:row['version'] for row in readback if row['pending']} == expected_versions

    with sqlite3.connect(tmp_path/'annotations.sqlite3') as db:
        assert db.execute('SELECT image_id, prior_version, actor FROM annotation_transfer_evidence ORDER BY image_id').fetchall() == [
            (item['image_id'], item['version'], 'isolated-test-actor') for item in current
        ]
    assert pool.scoped_member_ids(['0', '1', '2'], scope='project') == {'0', '1', '2'}
    assert pool.revision() == pool_revision
    assert repo.get('0')['content_sha256'] == 'a'*64


@pytest.mark.parametrize('drift', ['pool', 'material', 'annotation'])
def test_filtered_restore_rejects_drift_and_reconciles_original_scope(tmp_path, drift):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.negative_pool_api import create_negative_pool_router

    repo, pool = setup(tmp_path)
    repo.patch({str(index): {'content_sha256': str(index + 1) * 64} for index in range(4)})
    category = pool.category(name='warehouse')['id']
    pool.members(['0', '1', '2', '3'], category_ids=[category])
    annotations = AnnotationRepository(tmp_path)
    for image_id in ('0', '1', '3'):
        annotations.upsert(image_id, [], annotation_state='confirmed_empty', annotation_scope=['person'])
    excluded = annotations.get('1')
    original = tmp_path / repo.get('0')['object_key']
    original.parent.mkdir(exist_ok=True)
    original.write_bytes(b'original-image-fixture')

    app = FastAPI()
    app.include_router(create_negative_pool_router(lambda _: repo, lambda _: {}, lambda _, row: row,
        category_actor=lambda request, _: request.headers['x-test-actor']))
    base = '/api/v61/projects/demo/negative-pool/annotations/filtered-restore'
    allowed = ('plan_id', 'confirmation_credential', 'selection_digest')

    def preview(client):
        response = client.post(base+'/preview', json={
            'filters': {'query':'photo', 'category_ids':[category]}, 'excluded_image_ids':['1'],
            'revisions': {'negative_pool_revision': pool.revision(),
                          'material_revision': repo.current_revision(),
                          'annotation_revision': annotations.current_revision()},
        })
        assert response.status_code == 200, response.text
        plan = response.json()
        assert plan['selected_count'] == 3 and plan['already_pending'] == 1
        assert [item['image_id'] for item in plan['items']] == ['0', '3']
        return {key:plan[key] for key in allowed}, plan['items']

    with TestClient(app, headers={'x-test-actor':'reviewer'}) as client:
        listing = client.get(base.removesuffix('/annotations/filtered-restore'),
                             params={'category_id': category, 'page_size': 1, 'reader_view': True}).json()
        assert listing['total'] == 4 and listing['total_pages'] == 4 and len(listing['items']) == 1
        packet, _ = preview(client)
        assert client.post(base+'/confirm', json=packet).status_code == 422
        assert client.post(base+'/status', json=packet, headers={'x-test-actor':'other'}).status_code == 404
        assert client.post(base.replace('/demo/', '/other/')+'/status', json=packet).status_code == 404
        assert client.post(base.replace('/annotations/filtered-restore', '/members/filtered-removal')+'/status',
                           json=packet).status_code == 404
        if drift == 'pool':
            pool.category(name='other')
        elif drift == 'material':
            repo.patch({'3': {'content_sha256':'a'*64}})
        else:
            annotations.upsert('3', [], annotation_state='confirmed_empty', annotation_scope=['vehicle'])
        assert client.post(base+'/confirm', json={**packet, 'confirmed':True}).status_code == 409
        assert annotations.get('0')['annotation_state'] == 'confirmed_empty'
        packet, items = preview(client)
        expected = {item['image_id']: item['version'] + 1 for item in items}
        response = client.post(base+'/confirm', json={**packet, 'confirmed':True})
        assert response.status_code == 200, response.text
        assert {row['image_id']: row['version'] for row in response.json()['restored']} == expected
        assert client.post(base+'/confirm', json={**packet, 'confirmed':True}).status_code == 409
        revision = annotations.current_revision()
        status = client.post(base+'/status', json=packet).json()
        assert status['state'] == 'READBACK' and status['selection_digest'] == packet['selection_digest']
        assert {row['image_id']: row['version'] for row in status['items'] if row['pending']} == expected
        assert annotations.current_revision() == revision

    with sqlite3.connect(tmp_path/'annotations.sqlite3') as db:
        assert db.execute('SELECT image_id, prior_version, actor FROM annotation_transfer_evidence ORDER BY image_id').fetchall() == [
            (item['image_id'], item['version'], 'reviewer') for item in items
        ]
    assert annotations.get('1') == excluded
    assert pool.scoped_member_ids(['0', '1', '2', '3'], scope='project') == {'0', '1', '2', '3'}
    assert original.read_bytes() == b'original-image-fixture'


def test_membership_idempotence_multiple_categories_and_no_material_changes(tmp_path):
    repo,pool=setup(tmp_path)
    original=repo.get_many(['0','1'])
    a=pool.category(name='拿手机')['id']; b=pool.category(name='反光')['id']
    pool.members(['0','1'],category_ids=[a,b]); joined=pool.query()['items'][0]['negative_pool']['joined_at']
    pool.members(['0','1'],category_ids=[a,b])
    rows=pool.query()['items']
    assert len(rows)==2 and all(len(r['negative_pool']['categories'])==2 for r in rows)
    assert rows[0]['negative_pool']['joined_at']==joined
    pool.category(a,delete=True)
    assert pool.query()['total']==2
    pool.members(['0'],action='remove')
    assert pool.query()['total']==1
    assert repo.get_many(['0','1'])==original


def test_positive_upload_intent_does_not_create_training_gt_or_erase_labels(tmp_path):
    repo,pool=setup(tmp_path)
    before=repo.get('1')
    pool_revision=pool.revision()
    result=pool.set_positive_upload_intent(['1'],['fire','smoke'])
    after=repo.get('1')
    assert result['affected']==1
    assert after['upload_intended_label_codes']==['fire','smoke']
    assert after['labels']==before['labels']==['person']
    assert after.get('annotation_state')==before.get('annotation_state')
    assert after.get('annotation_scope')==before.get('annotation_scope')
    assert pool.query()['total']==0
    assert pool.revision()==pool_revision,'positive upload must not invalidate pool-only training selections'
    with pytest.raises(ValueError):
        pool.set_positive_upload_intent(['1','missing'],['fire'])
    assert repo.get('1')['upload_intended_label_codes']==['fire','smoke']


def test_upload_intent_endpoint_validates_active_project_labels_and_categories(tmp_path):
    from fastapi import FastAPI, HTTPException
    from platform_core.negative_pool_api import create_negative_pool_router
    repo, pool = setup(tmp_path)
    project = {'labels': ['fire', 'smoke', 'retired'], 'label_meta': [{}, {}, {'status': 'disabled'}]}
    def get_project(project_id):
        if project_id != 'allowed':
            raise HTTPException(403, 'forbidden')
        return project
    router = create_negative_pool_router(lambda _: repo, get_project, lambda _, row: row)
    app = FastAPI()
    app.include_router(router)
    endpoint = next(route.endpoint for route in router.routes if route.path.endswith('/upload-intent'))
    assert endpoint('allowed', {'sample_type': 'positive', 'image_ids': ['1'], 'label_codes': ['fire', 'smoke']})['affected'] == 1
    assert repo.get('1')['upload_intended_label_codes'] == ['fire', 'smoke']
    with pytest.raises(HTTPException) as disabled:
        endpoint('allowed', {'sample_type': 'positive', 'image_ids': ['1'], 'label_codes': ['retired']})
    assert disabled.value.status_code == 422
    category = pool.category(name='反光')
    assert endpoint('allowed', {'sample_type': 'negative', 'image_ids': ['1'], 'category_ids': [category['id']]})['affected'] == 1
    assert pool.query(category_ids=[category['id']])['total'] == 1
    assert repo.get('1')['upload_intended_label_codes'] == ['fire', 'smoke']
    assert repo.get('1')['labels'] == ['person'], 'negative classification never mutates formal labels'
    with pytest.raises(HTTPException) as forbidden:
        endpoint('forbidden', {'sample_type': 'negative', 'image_ids': ['1'], 'category_ids': [category['id']]})
    assert forbidden.value.status_code == 403
    # Ordinary uploads need no preselected target; negative categories are optional.
    assert endpoint('allowed', {'sample_type': 'positive', 'image_ids': ['2'], 'label_codes': []})['affected'] == 1
    assert 'upload_intended_label_codes' not in repo.get('2')
    assert endpoint('allowed', {'sample_type': 'negative', 'image_ids': ['2'], 'category_ids': []})['affected'] == 1
    assert '2' in {row['id'] for row in pool.query(uncategorized=True)['items']}


def test_filters_full_selection_and_atomic_rejection(tmp_path):
    repo,pool=setup(tmp_path)
    category=pool.category(name='干扰')['id']
    pool.members(['0','1','2','3'],category_ids=[category])
    assert pool.query(page_size=1)['total']==4
    assert len(pool.query(ids_only=True)['items'])==4
    assert pool.query(labels=['person'],category_ids=[category])['total']==2
    assert pool.query(query='photo3')['items'][0]['id']=='3'
    assert pool.query(review_status='unannotated')['total']==4
    assert len(pool.query(review_status='unannotated',ids_only=True)['items'])==4
    assert pool.query(joined_days=7)['total']==4
    assert pool.query(joined_to='2000-01-01')['total']==0
    day=pool.query()['items'][0]['negative_pool']['joined_at'][:10]
    assert pool.query(joined_from=day,joined_to=day)['total']==4
    assert len(pool.query(joined_from=day,joined_to=day,ids_only=True)['items'])==4
    with pytest.raises(ValueError):
        pool.members(['0','missing'],action='remove')
    assert pool.query()['total']==4
    row=repo.get('0'); row['_dataset_delete_claim']={'token':'active'}; repo.upsert_many([row])
    assert pool.query()['total']==3
    repo.patch({'1':{'annotation_needs_review':True}})
    assert pool.query(review_status='stale')['items'][0]['id']=='1'
    assert pool.query(review_status='stale',ids_only=True)['items']==['1']
    assert pool.query(review_status='unannotated')['total']==2
    with pytest.raises(ValueError):
        pool.members(['0'])


def test_router_filters_and_authorizes_all_operations(tmp_path):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from platform_core.negative_pool_api import create_negative_pool_router
    repo,pool=setup(tmp_path)
    def authorize(project):
        if project != 'allowed':
            raise HTTPException(403,'forbidden')
    app=FastAPI()
    app.include_router(create_negative_pool_router(lambda _:repo,authorize,lambda _,row:row))
    with TestClient(app) as client:
        base='/api/v61/projects/allowed/negative-pool'
        category=client.post(base+'/categories',json={'name':'反光'}).json()['id']
        assert client.post(base+'/members',json={'image_ids':['0','1'],'category_ids':[category]}).status_code==200
        assert client.get(base,params={'category_id':category,'label':'person'}).json()['total']==1
        assert client.get(base+'/ids',params={'category_id':category,'label':'person'}).json()['items']==['1']
        assert client.get('/api/v61/projects/forbidden/negative-pool').status_code==403
        assert client.post('/api/v61/projects/forbidden/negative-pool/members',json={'image_ids':['2']}).status_code==403

def test_algorithm_membership_isolated_and_legacy_not_inherited(tmp_path):
    repo, pool = setup(tmp_path)
    pool.members(['0'])
    pool.members(['1'], algorithm_id='fire')
    pool.members(['1','2'], algorithm_id='person')
    assert pool.candidate_ids(algorithm_id='fire') == ['1']
    assert pool.candidate_ids(algorithm_id='person') == ['1','2']
    # Management listing is project-wide: historical algorithm links do not
    # narrow or exclude public members any more.
    assert pool.query()['total'] == 3
    assert pool.scoped_member_ids(['1','2'], scope='algorithm', algorithm_id='fire') == {'1'}
    assert pool.scoped_member_ids(['1','2'], scope='project', algorithm_id='fire') == {'1','2'}
    pool.members(['1'], action='remove', algorithm_id='fire')
    assert pool.candidate_ids(algorithm_id='fire') == []
    assert pool.candidate_ids(algorithm_id='person') == ['1','2']
    assert repo.get('1') is not None


def test_algorithm_pool_read_does_not_initialize_or_certify_gt(tmp_path):
    repo, pool = setup(tmp_path)
    assert pool.query(algorithm_id='fire')['items'] == []
    assert pool.candidate_ids(algorithm_id='fire') == []
    original = repo.get('0')
    pool.members(['0'], algorithm_id='fire')
    row = pool.query(algorithm_id='fire')['items'][0]
    assert row['negative_pool']['qualification'] == 'pending_confirmation'
    assert repo.get('0') == original

def test_algorithm_scoped_api_validates_identity_and_keeps_legacy_separate(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.negative_pool_api import create_negative_pool_router
    from platform_core.algorithms import create_algorithm
    repo,pool=setup(tmp_path)
    algorithm=create_algorithm(repo.project_path/'algorithms.json', {'name':'Fire'}, '2026-11-04T00:00:00Z')
    app=FastAPI();app.include_router(create_negative_pool_router(lambda _:repo,lambda _: {},lambda _,row:row))
    with TestClient(app) as client:
        base='/api/v61/projects/p/negative-pool'
        # Writing a legacy algorithm-scoped membership still validates identity.
        assert client.post(base+'/members',json={'image_ids':['0'],'algorithm_id':'missing'}).status_code==400
        assert client.post(base+'/members',json={'image_ids':['0'],'algorithm_id':algorithm['id']}).status_code==200
        listing = client.get(base,params={'algorithm_id':algorithm['id']})
        assert listing.status_code==200
        assert listing.json()['total']==1
        # Browsing the project pool ignores a stale algorithm filter instead of
        # failing on algorithm identity or an external PT contract.
        assert client.get(base,params={'algorithm_id':'missing'}).json()['total']==1

def test_qualification_uses_formal_gt_and_scope_not_membership(tmp_path):
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.negative_pool import negative_pool_qualification
    repo,pool=setup(tmp_path)
    ann=AnnotationRepository(repo.project_path)
    # Unannotated original remains pending; a forged material flag cannot certify it.
    row=repo.get('0');row['annotation_state']='confirmed_empty'
    result=negative_pool_qualification(repo,[row],['fire'])
    assert result['0']['qualification']=='needs_review'  # Missing source SHA is not confirmable
    assert result['0']['effective_label_codes']==['fire']
    assert result['0']['expected_version']==0

def test_pool_listing_never_resolves_the_algorithm_pt_contract(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.algorithms import create_algorithm,save_algorithms
    from platform_core.negative_pool_api import create_negative_pool_router
    import platform_core.training_label_tasks as tasks
    repo,pool=setup(tmp_path)
    path=repo.project_path/'algorithms.json'
    algorithm=create_algorithm(path,{'name':'Person'},'now')
    algorithm['current_version_id']='v1';algorithm['versions']=[{'id':'v1'}]
    save_algorithms(path,[algorithm])
    pool.members(['0'])
    def resolve(*args,**kwargs):
        raise AssertionError('public pool management must not resolve a training label contract')
    monkeypatch.setattr(tasks,'resolve_training_label_contract',resolve)
    app=FastAPI();app.include_router(create_negative_pool_router(lambda _:repo,lambda _:{'labels':['person','fire']},lambda _,row:row))
    with TestClient(app) as client:
        endpoint='/api/v61/projects/p/negative-pool'
        response=client.get(endpoint,params={'algorithm_id':algorithm['id'],'target_label':'fire'})
        assert response.status_code==200
        assert response.json()['total']==1
        assert response.json()['scope_kind']=='project'
        assert response.json()['effective_label_codes']==[]


def test_pool_listing_rejects_material_revision_drift(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.negative_pool_api import create_negative_pool_router
    repo,pool=setup(tmp_path)
    pool.members(['0'])
    query=NegativePool.query
    def changed(self, **kwargs):
        result=query(self, **kwargs)
        repo.upsert({**repo.get('0'), 'needs_review':True, 'content_sha256':'f'*64})
        return result
    monkeypatch.setattr(NegativePool,'query',changed)
    app=FastAPI();app.include_router(create_negative_pool_router(lambda _:repo,lambda _:{},lambda _,row:row))
    with TestClient(app) as client:
        response=client.get('/api/v61/projects/p/negative-pool')
        assert response.status_code==409

def test_restore_receipt_survives_retry_and_unrelated_writes(tmp_path):
    repo,pool=setup(tmp_path)
    before=pool.member_snapshot('0')
    pool.members(['0'])
    revision=pool.revision()
    first=pool.restore_members({'0':before},expected_revision=revision,operation_id='undo-task-1')
    assert not pool.member_snapshot('0')['member']
    after=pool.revision()
    pool.members(['1'])
    second=pool.restore_members({'0':before},expected_revision=revision,operation_id='undo-task-1')
    assert second==first
    assert pool.member_snapshot('1')['member']
    assert pool.revision()==str(int(after)+1)
    with pytest.raises(ValueError,match='operation'):
        pool.restore_members({'1':before},expected_revision=revision,operation_id='undo-task-1')

def test_restore_without_matching_receipt_cannot_infer_success_from_revision(tmp_path):
    repo,pool=setup(tmp_path)
    before=pool.member_snapshot('0');pool.members(['0']);revision=pool.revision()
    pool.members(['1'])
    with pytest.raises(ValueError,match='revision'):
        pool.restore_members({'0':before},expected_revision=revision,operation_id='not-executed')
    assert pool.member_snapshot('0')['member']

def test_member_snapshot_uses_material_index_and_reads_legacy_project_pool(tmp_path):
    from contextlib import closing
    repo,pool=setup(tmp_path);pool.members(['0'],algorithm_id='algorithm')
    with closing(repo._connect()) as db:
        plan=' '.join(str(row[3]) for row in db.execute('EXPLAIN QUERY PLAN SELECT algorithm_id,joined_at FROM negative_pool_algorithm_members WHERE material_id=?',('0',)))
        assert 'SEARCH' in plan and 'ix_negative_pool_material_algorithm' in plan
        db.execute('DROP TABLE negative_pool_algorithm_members');db.commit()
    assert pool.member_snapshot('0')['algorithms']==[]

def test_restricted_identity_matches_the_original_correlated_predicate(tmp_path):
    """The set-based alias query must answer exactly what the per-candidate scan did."""
    import json
    from contextlib import closing
    from platform_core.negative_pool import _LIVE

    repo, pool = setup(tmp_path)
    digest = "a" * 64
    # 0 = live pool member, 1 = content alias of 0 that is not a member,
    # 2 = empty digest, 3 = pool member whose row is deleted, 9 = unknown id.
    repo.patch({"0": {"content_sha256": digest}, "1": {"content_sha256": digest},
                "2": {"content_sha256": ""}})
    pool.members(["0", "3"])
    repo.patch({"3": {"deleted": 1}})
    ids = ["0", "1", "2", "3", "9"]

    answer = pool.restricted_identity(ids)
    with closing(repo._connect()) as database:
        payload = json.dumps(ids)
        members = {str(row[0]) for row in database.execute(
            "SELECT m.id FROM materials m WHERE " + _LIVE
            + " AND m.id IN (SELECT value FROM json_each(?))"
            + " AND EXISTS (SELECT 1 FROM negative_pool_members n WHERE n.material_id=m.id)",
            [payload])}
        aliases = {str(row[0]) for row in database.execute(
            "SELECT m.id FROM materials m WHERE " + _LIVE
            + " AND m.id IN (SELECT value FROM json_each(?))"
            + " AND m.content_sha256<>''"
            + " AND EXISTS (SELECT 1 FROM negative_pool_members n"
            + " JOIN materials pm ON pm.id=n.material_id"
            + " WHERE pm.content_sha256=m.content_sha256 AND " + _LIVE.replace("m.", "pm.") + ")",
            [payload])}
    assert answer["member_ids"] == members == {"0"}
    assert answer["alias_ids"] == aliases - members == {"1"}


def test_restricted_identity_is_empty_without_pool_tables(tmp_path):
    """An uninitialised pool answers empty instead of failing or scanning."""
    repo, pool = setup(tmp_path)
    assert pool.restricted_identity(["0", "1"]) == {"member_ids": set(), "alias_ids": set()}


def test_disabling_one_category_keeps_the_other_membership(tmp_path):
    """G07.2: a disabled category must not erase another legal association."""
    repo, pool = setup(tmp_path)
    first = pool.category(name='反光')['id']
    second = pool.category(name='夜间')['id']
    pool.members(['0'], category_ids=[first, second])
    joined = pool.query()['items'][0]['negative_pool']
    disabled = pool.category(first, enabled=False)
    assert disabled['enabled'] in (False, 0)
    member = next(row for row in pool.query()['items'] if row['id'] == '0')
    remaining = {row['id'] for row in member['negative_pool']['categories']}
    assert second in remaining and first in remaining, member['negative_pool']
    assert member['negative_pool']['joined_at'] == joined['joined_at']
    # The disabled category stays visible with its flag off; the member keeps the row.
    offered = {row['id']: int(row['enabled']) for row in pool.categories()}
    assert offered[second] == 1 and offered[first] == 0
    # Re-enabling restores the same association instead of creating a new one.
    assert pool.category(first, enabled=True)['enabled'] in (True, 1)
    restored = next(row for row in pool.query()['items'] if row['id'] == '0')
    assert {row['id'] for row in restored['negative_pool']['categories']} == {first, second}
    assert restored['negative_pool']['joined_at'] == joined['joined_at']
