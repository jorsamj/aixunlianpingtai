import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from platform_core import remote_conversion_runtime as runtime
from platform_core.task_runtime import ExecutionFencedError


class Response:
    def __init__(self, value=None, content=b'', status=200):
        self.value, self.content, self.status_code = value, content, status

    def json(self):
        return self.value

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def contract(chip='bm1688'):
    return {'kind':'sophon','chip':chip,'precision':'fp16','batch':1,'num_core':1,'dynamic':False,
            'input_height':384,'input_width':640,'opset':12,'simplify':False,
            'preprocessing':{'owner':'caller','pixel_format':'rgb','mean':[0.0]*3,'scale':[1.0/255]*3,
                             'letterbox':True,'pad_value':114,'channel_format':'nchw','nms':'external','fuse_preprocess':False}}


def bundle(chip='bm1688', data=b'compiled', digest=None, mutate=None):
    bmodel={'name':'model.bmodel','size_bytes':len(data),'sha256':digest or hashlib.sha256(data).hexdigest()}
    onnx_data=b'isolated-onnx-protocol-fixture'
    onnx={'name':'model.onnx','size_bytes':len(onnx_data),'sha256':hashlib.sha256(onnx_data).hexdigest()}
    manifest = {'schema_version':1,'job_id':'same-id','target':contract(chip),'parameters':contract(chip),
        'source':{'sha256':hashlib.sha256(b'source').hexdigest(),'version_id':'v1','algorithm_id':'a1'},
        'onnx':{**onnx,'input_shapes':[[1,3,384,640]],'checker':'passed','runtime':'onnxruntime'},
        'sophon_validation':{'structure':'passed','chip':chip,'hardware_verified':False,
                             'inspection':f'BMODEL chip: {chip}', 'artifact':dict(bmodel),
                             'toolchain':{'available':True,'version':'isolated-protocol-fixture'},
                             'preprocessing':contract(chip)['preprocessing']},
        'outputs':[bmodel,onnx]}
    if mutate:mutate(manifest)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as zf:
        zf.writestr('manifest.json', json.dumps(manifest))
        zf.writestr('model.bmodel', data)
        zf.writestr('model.onnx',onnx_data)
    return stream.getvalue()


@pytest.fixture
def task(tmp_path, monkeypatch):
    source=tmp_path/'model.onnx';source.write_bytes(b'source')
    job={'id':'same-id','target':'sophon','status':'running','params':contract(),'source_path':str(source),
         'source_trace':{'sha256':hashlib.sha256(b'source').hexdigest(),'version_id':'v1','algorithm_id':'a1'},
         'remote_upload_attempted':True,'remote_job_id':'same-id'}
    (tmp_path/'job.json').write_text(json.dumps(job))
    monkeypatch.setattr('platform_core.secrets.KeyringSecretStore', lambda: SimpleNamespace(get=lambda r: 'secret'))
    context=SimpleNamespace(assert_current_execution=lambda: None, cancel_requested=lambda:False, heartbeat=lambda **k:None)
    return context, {'job_dir':str(tmp_path),'remote_connection':{'base_url':'http://isolated.invalid','secret_ref':'test'}}, tmp_path


@pytest.fixture
def unsubmitted_task(task):
    context, request, jd = task
    job = json.loads((jd/'job.json').read_text())
    job.pop('remote_upload_attempted')
    job.pop('remote_job_id')
    (jd/'job.json').write_text(json.dumps(job))
    return task


def test_recovery_before_upload_receipt_performs_first_post_with_same_id(unsubmitted_task):
    context, request, jd = unsubmitted_task
    uploaded=[]
    def post(url, **kwargs):
        saved=json.loads((jd/'job.json').read_text())
        assert saved['remote_upload_attempted'] is True
        assert saved['remote_job_id']==kwargs['data']['client_job_id']=='same-id'
        uploaded.append(url)
        return Response({'job_id':'same-id'})
    http=SimpleNamespace(post=post,get=lambda url,**kwargs:Response(content=bundle()) if url.endswith('.zip') else Response({'status':'done'}))
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert uploaded==['http://isolated.invalid/api/deploy/convert']
    assert job['status']=='blocked_by_hardware'


def test_legacy_remote_preprocessing_defaults_keep_old_inflight_task_recoverable(task):
    context, request, jd = task
    http = SimpleNamespace(get=lambda url, **kwargs:
        Response(content=bundle()) if url.endswith('.zip') else Response({'status': 'done'}))
    result = runtime.synchronize_remote_conversion(context, request, recovering=True, http=http)
    assert result['status'] == 'blocked_by_hardware'
    assert (jd / 'artifacts' / 'model.bmodel').is_file()
    # Pre-upgrade in-flight jobs keep working, but must never claim digest verification.
    assert result['legacy_manifest'] is True
    assert result['manifest_digest'] == ''
    assert result['manifest_integrity']['status'] == 'legacy_unverified_digest'
    assert result['manifest_integrity']['digest_verified'] is False
    manifest = json.loads((jd / 'artifacts' / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['legacy_manifest'] is True
    assert manifest['manifest_integrity']['legacy_manifest'] is True
    assert 'manifest_digest' not in manifest


def test_explicit_new_preprocessing_contract_requires_remote_evidence(task):
    context, request, jd = task
    job = json.loads((jd / 'job.json').read_text())
    job['params']['preprocessing'].update(resize_interpolation='opencv_linear',
                                          letterbox_mode='fixed_shape_center')
    (jd / 'job.json').write_text(json.dumps(job))
    legacy_http = SimpleNamespace(get=lambda url, **kwargs:
        Response(content=bundle()) if url.endswith('.zip') else Response({'status': 'done'}))
    rejected = runtime.synchronize_remote_conversion(context, request, recovering=True, http=legacy_http)
    assert rejected['status'] == 'failed'
    assert '已冻结' in rejected['error']
    assert not (jd / 'artifacts').exists()


def test_explicit_new_preprocessing_contract_accepts_exact_remote_evidence(task):
    context, request, jd = task
    job = json.loads((jd / 'job.json').read_text())
    job['params']['preprocessing'].update(resize_interpolation='opencv_linear',
                                          letterbox_mode='fixed_shape_center')
    (jd / 'job.json').write_text(json.dumps(job))
    def evidence(manifest):
        for section in ('target', 'parameters', 'sophon_validation'):
            manifest[section]['preprocessing'].update(resize_interpolation='opencv_linear',
                                                      letterbox_mode='fixed_shape_center')
    http = SimpleNamespace(get=lambda url, **kwargs:
        Response(content=bundle(mutate=evidence)) if url.endswith('.zip') else Response({'status': 'done'}))
    result = runtime.synchronize_remote_conversion(context, request, recovering=True, http=http)
    assert result['status'] == 'blocked_by_hardware'


def test_recovery_cancel_before_upload_receipt_never_posts(unsubmitted_task):
    context, request, jd = unsubmitted_task
    context.cancel_requested=lambda:True
    uploaded=[]
    http=SimpleNamespace(post=lambda url,**kwargs:uploaded.append(url) or Response())
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert job['status']=='stopped'
    assert not uploaded
    assert not job.get('remote_upload_attempted')


def test_lease_lost_after_upload_receipt_cannot_post(unsubmitted_task):
    context, request, jd = unsubmitted_task
    lost=False
    def assert_current():
        if lost:raise ExecutionFencedError('lease changed before POST')
    def heartbeat(**kwargs):
        nonlocal lost
        lost=True
    context.assert_current_execution=assert_current
    context.heartbeat=heartbeat
    uploaded=[]
    http=SimpleNamespace(post=lambda url,**kwargs:uploaded.append(url) or Response({'job_id':'same-id'}))
    with pytest.raises(ExecutionFencedError):
        runtime.synchronize_remote_conversion(context,request,http=http)
    assert not uploaded
    saved=json.loads((jd/'job.json').read_text())
    assert saved['remote_upload_attempted'] is True
    assert saved['remote_job_id']=='same-id'


def test_lease_lost_before_receipt_replace_cannot_commit(unsubmitted_task,monkeypatch):
    context, request, jd = unsubmitted_task
    before=(jd/'job.json').read_bytes()
    lost=False
    def assert_current():
        if lost:raise ExecutionFencedError('lease changed while writing receipt')
    original_write=Path.write_text
    def write_text(path,*args,**kwargs):
        nonlocal lost
        result=original_write(path,*args,**kwargs)
        if path.suffix=='.tmp':lost=True
        return result
    context.assert_current_execution=assert_current
    monkeypatch.setattr(Path,'write_text',write_text)
    http=SimpleNamespace(post=lambda *a,**kwargs:pytest.fail('fenced receipt must not upload'))
    with pytest.raises(ExecutionFencedError):
        runtime.synchronize_remote_conversion(context,request,http=http)
    assert (jd/'job.json').read_bytes()==before


def test_recovery_only_reads_existing_remote_id_and_preserves_unverified_artifact(task):
    context, request, jd=task
    calls=[]
    def get(url, **kwargs):
        calls.append(url)
        return Response(content=bundle()) if url.endswith('.zip') else Response({'status':'done','hardware_verified':True})
    http=SimpleNamespace(get=get, post=lambda *a,**k: pytest.fail('recovery must not POST a new job'))
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert job['status']=='blocked_by_hardware'
    assert job['hardware_verified'] is False
    assert (jd/'artifacts/model.bmodel').read_bytes()==b'compiled'
    assert all('/same-id' in url for url in calls)


def test_known_remote_id_without_new_receipt_is_still_read_only(task):
    context,request,jd=task
    saved=json.loads((jd/'job.json').read_text());saved.pop('remote_upload_attempted')
    (jd/'job.json').write_text(json.dumps(saved))
    uploaded=[]
    http=SimpleNamespace(post=lambda url,**kwargs:uploaded.append(url) or Response({'job_id':'same-id'}),
                         get=lambda url,**kwargs:Response(content=bundle()) if url.endswith('.zip') else Response({'status':'done'}))
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert job['status']=='blocked_by_hardware'
    assert not uploaded


def test_upload_timeout_resolves_same_client_identity(unsubmitted_task):
    context,request,jd=unsubmitted_task
    def post(url,**kwargs):
        saved=json.loads((jd/'job.json').read_text())
        assert saved['remote_job_id']=='same-id'
        assert kwargs['data']['client_job_id']=='same-id'
        raise requests.Timeout('ambiguous upload')
    http=SimpleNamespace(post=post,get=lambda url,**k: Response(content=bundle()) if url.endswith('.zip') else Response({'status':'done'}))
    assert runtime.synchronize_remote_conversion(context,request,http=http)['status']=='blocked_by_hardware'


def test_recovery_missing_job_never_creates_replacement(task):
    context,request,jd=task
    http=SimpleNamespace(get=lambda *a,**k:Response(status=404),post=lambda *a,**k:pytest.fail('no blind recreation'))
    assert runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)['status']=='failed'
    assert not (jd/'artifacts').exists()


@pytest.mark.parametrize('content',[bundle('bm1684x'),bundle(digest='0'*64)])
def test_invalid_remote_artifact_is_not_published(task,content):
    context,request,jd=task
    http=SimpleNamespace(get=lambda url,**k:Response(content=content) if url.endswith('.zip') else Response({'status':'done'}))
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert job['status']=='failed'
    assert not (jd/'artifacts').exists()


@pytest.mark.parametrize('section,field,value',[
    ('source','sha256','0'*64),('source','version_id','other-version'),('source','algorithm_id','other-algorithm'),
    ('target','precision','fp32'),('target','batch',2),('target','input_height',640),
    ('parameters','batch',2),('parameters','precision','fp32'),
    ('onnx','input_shapes',[[1,3,640,640]]),('onnx','input_shapes',[[1,3,'height',640]]),
    ('onnx','checker','failed'),('onnx','runtime','unverified'),('onnx','sha256','0'*64),
    ('sophon_validation','structure','missing'),('sophon_validation','chip','bm1684x'),
    ('sophon_validation','artifact',{'name':'model.bmodel','size_bytes':8,'sha256':'0'*64}),
    ('sophon_validation','inspection','BMODEL chip: bm1684x'),
    ('sophon_validation','preprocessing',{'owner':'compiler'}),
])
def test_remote_manifest_requires_same_version_shape_and_structure(task,section,field,value):
    context,request,jd=task
    content=bundle(mutate=lambda manifest:manifest[section].update({field:value}))
    http=SimpleNamespace(get=lambda url,**kwargs:Response(content=content) if url.endswith('.zip') else Response({'status':'done'}))
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert job['status']=='failed'
    assert not (jd/'artifacts').exists()


@pytest.mark.parametrize('name',['../escape','/absolute','folder\\escape','C:/escape'])
def test_zip_rejects_unsafe_entries(tmp_path,name):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as zf:
        member = zipfile.ZipInfo('placeholder')
        member.filename = name
        zf.writestr(member,b'bad')
    with zipfile.ZipFile(io.BytesIO(stream.getvalue())) as zf:
        with pytest.raises(ValueError):runtime.safe_extract_zip(zf,tmp_path)


def test_cancel_stops_exact_remote_job(task):
    context,request,jd=task
    context.cancel_requested=lambda:True
    urls=[]
    http=SimpleNamespace(post=lambda url,**k:urls.append(url) or Response())
    job=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert job['status']=='stopped'
    assert urls==['http://isolated.invalid/api/deploy/jobs/same-id/stop']


def test_cancel_before_upload_never_starts_remote_work(unsubmitted_task):
    context,request,jd=unsubmitted_task
    context.cancel_requested=lambda:True
    http=SimpleNamespace(post=lambda *a,**k:pytest.fail('pre-upload cancellation must not start a remote task'))
    job=runtime.synchronize_remote_conversion(context,request,http=http)
    assert job['status']=='stopped'
    assert not job.get('remote_upload_attempted')


def test_expired_remote_deadline_keeps_syncing_original_job_without_stop(task):
    context,request,jd=task
    job=json.loads((jd/'job.json').read_text());job['remote_deadline']=1;(jd/'job.json').write_text(json.dumps(job))
    gets=[]
    posts=[]
    remote={'id':'same-id','attempt':1,'status':'failed','stage':'转换失败',
            'error':'TPU IR 输出归属未确认','error_code':'SOPHON_OUTPUT_BINDING_FAILED',
            'solution':'保留诊断'}
    http=SimpleNamespace(
        get=lambda url,**k: gets.append(url) or Response(remote),
        post=lambda url,**k: posts.append(url) or Response(),
    )
    result=runtime.synchronize_remote_conversion(context,request,recovering=True,http=http)
    assert gets==['http://isolated.invalid/api/deploy/jobs/same-id']
    assert posts==[]  # never auto-stop or resubmit due to the old deadline
    assert result['status']=='failed'
    assert result['error_code']=='SOPHON_OUTPUT_BINDING_FAILED'
    saved=json.loads((jd/'job.json').read_text(encoding='utf-8'))
    assert saved['remote_job_id']=='same-id'
    assert saved.get('error_code')!='REMOTE_CONVERSION_TIMEOUT'


def test_fenced_owner_cannot_write_or_create_remote_job(task):
    context,request,jd=task
    before=(jd/'job.json').read_bytes()
    def fenced():raise ExecutionFencedError('lost lease')
    context.assert_current_execution=fenced
    with pytest.raises(ExecutionFencedError):
        runtime.synchronize_remote_conversion(context,request,http=SimpleNamespace())
    assert (jd/'job.json').read_bytes()==before


def test_remote_tool_disappeared_keeps_environment_error(unsubmitted_task):
    context,request,jd=unsubmitted_task
    http=SimpleNamespace(post=lambda *a,**k:Response({'detail':{'code':'TPU_MLIR_UNAVAILABLE','error':'compiler unavailable','solution':'configure compiler'}},status=400))
    job=runtime.synchronize_remote_conversion(context,request,http=http)
    assert job['error_code']=='TPU_MLIR_UNAVAILABLE'


@pytest.mark.parametrize('mode',['recover','cancel','timeout','fenced'])
def test_existing_conversion_handler_with_real_queue_and_lease(task,monkeypatch,mode):
    from platform_core.deployment.conversion_tasks import ConversionHandler
    from platform_core.task_runtime import ArtifactStore,FencedTaskRepository,TaskKind,TaskRecord,TaskStatus,WorkerContext
    _,request,jd=task
    request.update(execution_mode='remote',target='sophon')
    artifacts=ArtifactStore(jd/'durable-artifacts')
    repository=FencedTaskRepository(jd/'tasks.sqlite3')
    artifacts.atomic_write_json('same-id','request.json',request)
    repository.create(TaskRecord.new('same-id','p',TaskKind.MODEL_CONVERSION,'request.json','conversion:sophon',required_capabilities=('conversion.runtime',)))
    assert repository.claim_next('ineligible',[TaskKind.MODEL_CONVERSION],set()) is None
    lease=repository.claim_next('owner',[TaskKind.MODEL_CONVERSION],{'conversion.runtime'})
    assert lease is not None
    assert repository.claim_next('second-owner',[TaskKind.MODEL_CONVERSION],{'conversion.runtime'}) is None
    context=WorkerContext(lease.task,lease,repository,artifacts)
    gets=[];stops=[]
    def get(url,**kwargs):
        gets.append(url)
        return Response(content=bundle()) if url.endswith('.zip') else Response({'status':'done'})
    monkeypatch.setattr(runtime.requests,'get',get)
    monkeypatch.setattr(runtime.requests,'post',lambda url,**kwargs:stops.append(url) or Response())
    if mode=='cancel':repository.request_cancel('same-id')
    if mode=='timeout':
        # Historical remote_deadline in the past must not fail or stop the
        # recovered remote conversion; it keeps syncing the same job.
        job=json.loads((jd/'job.json').read_text());job['remote_deadline']=1;(jd/'job.json').write_text(json.dumps(job))
    if mode=='fenced':
        context.mark_lease_lost()
        with pytest.raises(ExecutionFencedError):ConversionHandler().recover(context)
        assert not gets and not stops
        assert not artifacts.artifact_path('same-id','conversion/result.json').exists()
    else:
        status,result_ref=ConversionHandler().recover(context)
        expected={'recover':TaskStatus.BLOCKED_BY_HARDWARE,'cancel':TaskStatus.CANCELLED,
                  'timeout':TaskStatus.BLOCKED_BY_HARDWARE}[mode]
        assert status is expected
        result=artifacts.read_json('same-id',result_ref)
        assert result['hardware_verified'] is False
        if mode=='cancel':assert stops==['http://isolated.invalid/api/deploy/jobs/same-id/stop']
        else:assert stops==[]


def test_csc_remote_reference_matches_frozen_contract_and_rejects_tampering(tmp_path):
    from platform_core.conversion import validate_target, file_record
    from platform_core.conversion_csc import write_csc_deployment_bundle
    directory=tmp_path/'remote';directory.mkdir()
    with zipfile.ZipFile(io.BytesIO(bundle())) as archive:archive.extractall(directory)
    manifest=json.loads((directory/'manifest.json').read_text())
    request={**contract(),'csc':{'preset':'bt601_limited','input_format':'NV12','deployment_contract_acknowledged':True}}
    expected=validate_target('sophon',request)
    manifest['target']=expected;manifest['parameters']=expected
    manifest['execution_evidence']={'csc':expected['csc_contract']}
    write_csc_deployment_bundle(directory,expected['csc_contract'],include_reference_sources=False)
    manifest['outputs'].extend(file_record(directory/name,relative_to=directory) for name in
        ('csc_deployment_contract.json','csc_deployment_reference.zip'))
    (directory/'manifest.json').write_text(json.dumps(manifest))
    source=tmp_path/'source.onnx';source.write_bytes(b'source')
    job={'id':'same-id','params':request,'source_path':str(source),'source_trace':manifest['source']}
    assert runtime.validate_remote_artifacts(directory,job)['target']['csc_contract']['applied'] is False
    (directory/'csc_deployment_reference.zip').write_bytes(b'tampered')
    manifest['outputs']=[file_record(directory/entry['name'],relative_to=directory) for entry in manifest['outputs']]
    (directory/'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='可信参考'):
        runtime.validate_remote_artifacts(directory,job)


def _freeze_manifest_digest(manifest):
    """Attach the new immutable source-manifest block plus its canonical digest."""
    from platform_core.conversion import source_manifest_digest
    manifest['source_manifest'] = {
        'schema_version': 1,
        'source': {'sha256': manifest['source']['sha256']},
        'onnx': {'sha256': manifest['onnx']['sha256']},
        'outputs': [dict(record) for record in manifest['outputs']],
    }
    manifest['manifest_digest'] = source_manifest_digest(manifest)


def _new_contract_bundle(*, tamper=False, with_digest=True):
    def mutate(manifest):
        if with_digest:
            _freeze_manifest_digest(manifest)
            if tamper:
                manifest['manifest_digest'] = '0' * 64
    return bundle(mutate=mutate)


def _candidate_bundle(job_id="same-id", source_sha="", chip="bm1688"):
    from platform_core.deployment import sophon_candidate, sophon_warning
    from platform_core.conversion import file_record

    import tempfile
    data = b"isolated-candidate-bmodel"
    onnx_data = b"isolated-onnx-protocol-fixture"
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        bmodel = root / "model.bmodel"; bmodel.write_bytes(data)
        onnx = root / "model.onnx"; onnx.write_bytes(onnx_data)
        identity = {"project_id": "p1", "source_sha256": source_sha or hashlib.sha256(b"source").hexdigest()}
        source_identity = {"job_id": job_id, "algorithm_id": "a1", "version_id": "v1",
                           "source_sha256": source_sha or hashlib.sha256(b"source").hexdigest()}
        warning = sophon_warning.build_numeric_warning(
            differences=[{
                "schema": "sophon-numeric-difference-v1", "status": "failed",
                "metric": "coordinate_max_abs_error", "message": "数值对照有差异",
                "stage": "TOP_MLIR_SUPPLEMENTAL_SAMPLE", "sample_id": "bright",
                "output_name": "output_Concat", "actual": 0.00381469726562,
                "reference_threshold": 0.00244140625,
                "details": {"max_abs_error": 0.00381469726562, "budget": 0.00244140625,
                            "thresholds_checked": True, "nms_checked": True},
                "checks": {"coordinates": "failed", "nms": "passed"},
            }],
            samples=[{"id": "bright", "source_vs_top": {"status": "failed"}}],
            official={"transform_status": "FAILED", "exit_code": 1, "tolerance": "0.99,0.99",
                      "failed_tensors": ["score_Sigmoid"], "original_compared": 2,
                      "sdk_version": "1.30.2"},
            contract={"input_shape": [1, 3, 640, 640]}, source_identity=source_identity,
            attempt=1, checkpoint_identity_sha256=sophon_warning.digest(identity),
        )
        record = {
            "schema": sophon_candidate.CANDIDATE_RECEIPT_SCHEMA, "schema_version": 1,
            "status": "CANDIDATE", "terminal_status": "candidate_ready",
            "compiler_numeric_status": "NUMERIC_DIFFERENCES_RECORDED",
            "official_transform_status": "FAILED",
            "formal_activation_eligible": False, "hardware_verified": False,
            "chip": chip, "precision": "fp16", "inspection": f"BMODEL chip: {chip}",
            "artifact": file_record(bmodel), "onnx": file_record(onnx),
            "source_identity": source_identity, "attempt": 1,
            "checkpoint_identity_sha256": sophon_warning.digest(identity),
            "quality_warning": warning, "unfinished_verifications": ["真实图片诊断与目标板端推理未验证"],
        }
        public = sophon_candidate.public_candidate_projection(record)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as zf:
            zf.writestr("sophon_candidate.json", json.dumps(record))
            zf.writestr("sophon_quality_warning.json", json.dumps(warning))
            zf.writestr("model.bmodel", data)
            zf.writestr("model.onnx", onnx_data)
        return stream.getvalue(), public


def _mark_new_contract(job_dir):
    job = json.loads((job_dir / 'job.json').read_text())
    job['params']['source_manifest_schema'] = 1
    (job_dir / 'job.json').write_text(json.dumps(job))


def _zip_done_http(payload):
    from types import SimpleNamespace as _SimpleNamespace
    return _SimpleNamespace(get=lambda url, **kwargs:
        Response(content=payload) if url.endswith('.zip') else Response({'status': 'done'}))


def test_new_contract_remote_manifest_missing_digest_fails_closed(task):
    context, request, jd = task
    _mark_new_contract(jd)
    result = runtime.synchronize_remote_conversion(
        context, request, recovering=True, http=_zip_done_http(_new_contract_bundle(with_digest=False)))
    assert result['status'] == 'failed'
    assert 'manifest_digest' in result['error']
    assert not (jd / 'artifacts').exists()


def test_new_contract_remote_manifest_valid_digest_is_recorded(task):
    context, request, jd = task
    _mark_new_contract(jd)
    result = runtime.synchronize_remote_conversion(
        context, request, recovering=True, http=_zip_done_http(_new_contract_bundle()))
    assert result['status'] == 'blocked_by_hardware'
    assert result['legacy_manifest'] is False
    assert len(result['manifest_digest']) == 64
    assert result['manifest_integrity']['status'] == 'digest_verified'
    assert result['manifest_integrity']['digest_verified'] is True
    manifest = json.loads((jd / 'artifacts' / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['manifest_digest'] == result['manifest_digest']
    assert manifest['manifest_integrity']['status'] == 'digest_verified'
    from platform_core.conversion import verify_source_manifest_digest
    assert verify_source_manifest_digest(manifest)['valid'] is True


def test_remote_candidate_sync_preserves_terminal_evidence_and_reconnect_does_not_resubmit(task):
    context, request, jd = task
    payload, public = _candidate_bundle()
    remote_job = {
        "status": "candidate_ready", "stage": "候选已生成",
        "message": "候选已生成 · 数值对照有差异", "progress": 100,
        "sophon_candidate": public, "sophon_quality_warning": public["quality_warning"],
        "finished_at": "2026-12-31T00:00:00Z", "conversion_finished_at": "2026-12-31T00:00:00Z",
    }
    calls = {"get": [], "post": []}

    def get(url, **kwargs):
        calls["get"].append(url)
        if url.endswith(".zip"):
            return Response(content=payload)
        return Response(remote_job)

    def post(url, **kwargs):
        calls["post"].append(url)
        raise AssertionError("reconnect must not resubmit a remote conversion")

    http = SimpleNamespace(get=get, post=post)
    result = runtime.synchronize_remote_conversion(context, request, recovering=True, http=http)
    assert result["status"] == "candidate_ready"
    assert result["conversion_status"] == "candidate_ready"
    assert result["validation_status"] == "candidate_unverified"
    assert result["hardware_verified"] is False
    assert result["sophon_candidate"]["terminal_status"] == "candidate_ready"
    assert result["sophon_candidate"]["numeric_status"] == "failed"
    assert result["sophon_quality_warning"]["status"] == "failed"
    assert result["sophon_quality_warning"]["numeric_verification"] == "failed"
    assert result["sophon_quality_warning"]["official"]["transform_status"] == "FAILED"
    assert result["outputs"] and all(row["sha256"] for row in result["outputs"])
    assert (jd / "artifacts" / "sophon_candidate.json").is_file()
    assert (jd / "artifacts" / "model.bmodel").read_bytes() == b"isolated-candidate-bmodel"
    assert calls["post"] == []
    saved = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    assert saved["status"] == "candidate_ready"
    assert saved["sophon_quality_warning"]["status"] == "failed"
    before = len(calls["get"])
    again = runtime.synchronize_remote_conversion(context, request, recovering=True, http=http)
    assert again["status"] == "candidate_ready"
    assert len(calls["get"]) == before
    assert calls["post"] == []


def _binding_diagnostic(*, job_id="same-id", attempt=1, argv=None, version="v1.30.2-20260831"):
    not_executed = [{
        "stage": "Sophon TPU IR 官方数值比较", "check": "compare_sophon_outputs",
        "reason": "tpu_ir_output_binding_unconfirmed", "executed": False,
    }]
    return {
        "schema": "sophon-failure-diagnostic-v1", "job_id": job_id, "attempt": attempt,
        "sdk": {"version": version, "chip": "bm1688", "precision": "fp16"},
        "compile": {"status": "completed", "model_deploy": {
            "argv": argv or ["--quantize", "F16", "--mlir", "<path>", "--model", "<path>"],
            "split_simulation": True, "skip_validation": True, "gen_test_input": True,
            "compare_all": False, "exit_code": 0, "stdout_recorded": False}},
        "bmodel_structure": {"status": "passed"},
        "compiler_output_mapping": {"status": "MISSING", "source": "",
                                    "evidence": "no_trusted_compiler_mapping_artifact"},
        "tpu_ir_mapping": {
            "schema": "sophon-output-binding-status-v1", "status": "UNCONFIRMED",
            "category": "output_binding", "stage": "TPU IR 输出归档",
            "cause": "competing_sdk_alias_candidates", "expected": "output0",
            "expected_shape": [1, 8, 8400], "expected_dtype": "<f4",
            "candidates": [
                {"name": "output_Concat", "shape": [1, 3, 32, 32], "dtype": "<f4"},
                {"name": "output_Concat_f32", "shape": [1, 3, 32, 32], "dtype": "<f4"}],
            "candidate_names": ["output_Concat", "output_Concat_f32"],
            "file_state": "present", "mapping_source": "none",
            "mapping_evidence": "no_trusted_compiler_mapping_artifact",
            "selection": None, "selection_basis": "",
            "evidence_identity": {"onnx": {"name": "model.onnx", "sha256": "a" * 64,
                                           "size_bytes": 123}},
            "not_executed": not_executed,
        },
        "independent_source_comparison": {"status": "NOT_EXECUTED", "evidence": None,
                                          "differences_recorded": False},
        "not_executed": not_executed,
    }


def _failed_remote(diagnostic=None, *, job_id="same-id", attempt=1, extra=None):
    remote_job = {
        "id": job_id, "attempt": attempt,
        "status": "failed", "stage": "转换失败", "progress": 45,
        "message": "TPU IR 输出归属未确认", "error": "TPU IR 输出归属未确认",
        "error_code": "SOPHON_OUTPUT_BINDING_FAILED",
        "solution": "保留本次 BMODEL、质量告警与未执行检查报告",
    }
    if diagnostic is not None:
        remote_job["sophon_failure_diagnostic"] = diagnostic
    if extra:
        remote_job.update(extra)
    return remote_job


def test_remote_failed_binding_sync_accepts_matching_sanitized_diagnostic(task):
    context, request, jd = task
    # Local scheduling attempt 2 recovered the same remote job created with
    # authoritative remote conversion attempt 1; local attempt must not be
    # mistaken for the remote compile attempt.
    context.task = SimpleNamespace(attempt=2)
    diagnostic = _binding_diagnostic()
    remote_job = _failed_remote(diagnostic)

    def get(url, **kwargs):
        if url.endswith(".zip"):
            raise AssertionError("failed diagnostic job must not download artifacts")
        return Response(remote_job)

    http = SimpleNamespace(get=get, post=lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("reconnect must not resubmit")))
    result = runtime.synchronize_remote_conversion(context, request, recovering=True, http=http)
    assert result["status"] == "failed"
    assert result["error_code"] == "SOPHON_OUTPUT_BINDING_FAILED"
    assert result["sophon_failure_diagnostic"] == diagnostic
    saved = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["sophon_failure_diagnostic"] == diagnostic
    assert not list((jd / "artifacts").glob("*.bmodel")) if (jd / "artifacts").exists() else True


@pytest.mark.parametrize("case", ["wrong_job", "remote_id_mismatch",
                                  "stale_diagnostic_attempt", "unsanitized_path",
                                  "missing_compiler_mapping", "old_remote_without_diagnostic",
                                  "old_remote_without_authoritative_attempt"])
def test_remote_failed_binding_sync_rejects_untrusted_diagnostic_but_keeps_failure(task, case):
    context, request, jd = task
    context.task = SimpleNamespace(attempt=2)
    diagnostic = _binding_diagnostic()
    remote_attempt = 1
    if case == "wrong_job":
        diagnostic = _binding_diagnostic(job_id="other-job")
    elif case == "remote_id_mismatch":
        remote_job = _failed_remote(diagnostic, job_id="other-remote-id")
    elif case == "stale_diagnostic_attempt":
        # Remote receipt attempt 2 vs diagnostic attempt 1: stale diagnostic.
        diagnostic = _binding_diagnostic(attempt=1)
        remote_attempt = 2
    elif case == "unsanitized_path":
        diagnostic = _binding_diagnostic(argv=["--model", "/data/platform-data/secret.bmodel"])
    elif case == "missing_compiler_mapping":
        diagnostic = dict(diagnostic)
        diagnostic.pop("compiler_output_mapping")
    if case != "remote_id_mismatch":
        remote_job = _failed_remote(diagnostic, attempt=remote_attempt)
        if case == "old_remote_without_diagnostic":
            remote_job = _failed_remote(None, attempt=remote_attempt)
        if case == "old_remote_without_authoritative_attempt":
            remote_job.pop("attempt", None)
    # A stale diagnostic persisted from an earlier attempt must be removed too.
    saved_before = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    saved_before["sophon_failure_diagnostic"] = _binding_diagnostic(attempt=1)
    saved_before["sophon_quality_warning"] = {"stale": True}
    (jd / "job.json").write_text(json.dumps(saved_before), encoding="utf-8")
    log_text = "remote convert log preserved"
    calls = {"zip": 0}

    def get(url, **kwargs):
        if url.endswith(".zip"):
            calls["zip"] += 1
            raise AssertionError("failed diagnostic job must not download artifacts")
        if url.endswith("/log"):
            return Response(content=log_text.encode("utf-8"))
        return Response(remote_job)

    http = SimpleNamespace(get=get, post=lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("reconnect must not resubmit")))
    result = runtime.synchronize_remote_conversion(context, request, recovering=True, http=http)
    assert result["status"] == "failed"
    assert result["error_code"] == "SOPHON_OUTPUT_BINDING_FAILED"
    assert result["error"] == "TPU IR 输出归属未确认"
    assert result.get("sophon_failure_diagnostic") is None
    assert result.get("sophon_quality_warning") is None
    assert calls["zip"] == 0
    saved = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert "sophon_failure_diagnostic" not in saved
    assert "sophon_quality_warning" not in saved
    assert not list((jd / "artifacts").glob("*.bmodel")) if (jd / "artifacts").exists() else True


def test_new_contract_remote_manifest_tampered_digest_fails_closed(task):
    context, request, jd = task
    _mark_new_contract(jd)
    result = runtime.synchronize_remote_conversion(
        context, request, recovering=True, http=_zip_done_http(_new_contract_bundle(tamper=True)))
    assert result['status'] == 'failed'
    assert 'manifest_digest' in result['error']
    assert not (jd / 'artifacts').exists()
