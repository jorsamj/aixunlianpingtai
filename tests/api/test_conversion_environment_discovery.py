from datetime import datetime, timezone
import json
import os
import time
import pytest
from platform_core.secrets import MemorySecretStore

import app as api
from platform_core.conversion_resource_detection import resource_configuration_key, environment_fingerprint
from platform_core.conversion_environment_discovery import (
    ConversionEnvironmentDiscoveryReq, _agent_candidates, _from_resource, discover_conversion_environments,
)
import platform_core.conversion_environment_discovery as discovery_module


@pytest.fixture(autouse=True)
def allow_isolated_discovery_project(monkeypatch):
    """The API-level authorization path is tested separately; other cases use isolated project p."""
    monkeypatch.setattr(api,'_authorize_business_file_project',
                        lambda project_id: {'id':project_id} if project_id=='p'
                        else (_ for _ in ()).throw(api.HTTPException(status_code=404,detail='文件不存在或无权访问')))


def _setup_resources(tmp_path,monkeypatch):
    file=tmp_path/'deploy_resources.json'
    now=datetime.now(timezone.utc).isoformat()
    local={'id':'local-rk','name':'本机 RKNN 环境','kind':'rockchip','mode':'local','status':'ready',
           'targets':['rockchip'],'supported_chips':['rk3588'],'supported_precisions':['fp16','int8'],
           'version':'2.3.2','last_checked_at':now,'config_revision':'loc-1','python_path':'/isolated/venv/python',
           'api_key':'legacy-inline-secret-must-not-migrate',
           'message':'旧检测错误包含凭据 legacy-inline-secret-must-not-migrate 不得透传'}
    local['detection_config_key']=resource_configuration_key(local)
    local['detection_environment_fingerprint']=environment_fingerprint(local)
    expired={'id':'remote-old','name':'远程过期 RKNN','kind':'rockchip','mode':'remote','status':'ready',
             'targets':['rockchip'],'supported_chips':['rk3576'],'supported_precisions':['int8'],
             'version':'2.3.0','last_checked_at':'2000-01-01T00:00:00+00:00','config_revision':'rem-1',
             'base_url':'http://old.invalid:8030',
             'secret_ref':'xjalgo:deploy-resource:remote-old'}
    raw=[local,expired,{'id':'bad-row','mode':'agent','kind':'rockchip'}]
    original=json.dumps(raw,ensure_ascii=False)
    file.write_text(original,encoding='utf-8')
    monkeypatch.setattr(api,'DEPLOY_RESOURCES_FILE',file)
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [
            {'node_id':'node-a','display_name':'节点甲','connection_mode':'agent','online':True,
             'effective_capabilities':['conversion.rknn'],'runtime':{'rknn_toolkit2':{'available':True,
             'version':'2.3.2','supported_chips':['rk3588'],'supported_precisions':['fp16']}},'last_heartbeat_at':now},
            {'node_id':'node-offline','display_name':'节点乙离线','connection_mode':'agent','online':False,
             'effective_capabilities':['conversion.rknn'],'runtime':{'rknn_toolkit2':{'available':True,
             'version':'2.3.2','supported_chips':['rk3576']}},'last_heartbeat_at':now},
            {'node_id':'node-onnx','display_name':'节点丙ONNX','connection_mode':'agent','online':True,
             'effective_capabilities':['conversion'],'runtime':{},'last_heartbeat_at':now},
        ]
    monkeypatch.setattr(api,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    return file,original,now


def _post_agent_nodes(count=1,*,environment='env-a',checked_at=None,online=True,authorized=True):
    stamp=checked_at or datetime.now(timezone.utc).isoformat()
    return [{'node_id':f'post-node-{index}','display_name':f'新建节点{index}','connection_mode':'agent',
        'online':online,'effective_capabilities':['conversion.rknn'] if authorized else [],
        'last_heartbeat_at':stamp,'runtime':{'environment_id':environment,'rknn_toolkit2':{
            'available':True,'version':'2.3.2','checked_at':stamp,'supported_chips':['rk3588'],
            'chip_capabilities':{'rk3588':{'precisions':['fp16']}}}}} for index in range(count)]


def _install_agent_write_counter(api,monkeypatch):
    class CountingStore(MemorySecretStore):
        def __init__(self):super().__init__();self.set_calls=0
        def set(self,reference,value):self.set_calls+=1;super().set(reference,value)
    secrets=CountingStore();monkeypatch.setattr(api,'MODEL_SECRET_STORE',secrets)
    saves=[];original_save=api._save_deploy_resources
    def counting_save(items):saves.append(len(items));return original_save(items)
    monkeypatch.setattr(api,'_save_deploy_resources',counting_save)
    return secrets,saves


def _real_agent_registry(tmp_path,monkeypatch,*,with_rknn=True,with_checked_at=True):
    from tests.unit.test_service_nodes import registry
    from platform_core import conversion_management_service as management_service
    repository,nodes=registry(tmp_path)
    allowed=['conversion']+(['conversion.rknn'] if with_rknn else [])
    _,token=nodes.create({'node_id':'real-agent','display_name':'真实注册表节点','allowed_capabilities':allowed})
    stamp=datetime.now(timezone.utc).isoformat()
    runtime={'python_executable':'/isolated/onnx/py-a','environment_id':'env-a'}
    if with_checked_at:runtime['checked_at']=stamp
    if with_rknn:
        runtime['rknn_toolkit2']={'available':True,'version':'2.3.2','supported_chips':['rk3588'],
            'chip_capabilities':{'rk3588':{'precisions':['fp16']}},'python_executable':'/isolated/rknn/py-a'}
        if with_checked_at:runtime['rknn_toolkit2']['checked_at']=stamp
    nodes.heartbeat('real-agent',token,{'reported_capabilities':allowed,'runtime':runtime})
    monkeypatch.setattr(api,'ServiceNodeRepository',lambda _repository:nodes)
    monkeypatch.setattr(management_service,'ServiceNodeRepository',lambda _repository:nodes)
    return repository,nodes,token,runtime


def _one_candidate(client,kind):
    return next(item for item in client.post('/api/v66/projects/p/conversion-environment/discover',
        json={'mode':'agent','kind':kind}).json()['items'] if item['kind']==kind)


def test_discovery_is_read_only_and_maps_sources_without_leaking_legacy_keys(client,monkeypatch,tmp_path):
    file,original,now=_setup_resources(tmp_path,monkeypatch)
    before=file.stat().st_mtime_ns
    first=client.post('/api/v66/projects/p/conversion-environment/discover',json={})
    assert first.status_code==200,first.text
    body=first.json()
    assert body['ok'] is True and body['read_only'] is True and body['project_id']=='p'
    assert body['total']==7 and len(body['items'])==7, body
    assert 'legacy-inline-secret' not in first.text and 'secret_ref' not in first.text
    assert '[redacted]' in first.text
    local=next(item for item in body['items'] if item['resource_id']=='local-rk')
    assert local['state']=='available' and local['sdk_version']=='2.3.2'
    assert local['chip_capabilities'][0]['chip']=='rk3588'
    assert local['chip_capabilities'][0]['precisions']==['fp16','int8']
    expired=next(item for item in body['items'] if item['resource_id']=='remote-old')
    assert expired['state']=='expired' and expired['reason_code']=='review_due'
    node=next(item for item in body['items'] if item['node_id']=='node-a')
    assert node['state']=='available' and node['chip_capabilities'][0]['chip']=='rk3588'
    offline=next(item for item in body['items'] if item['node_id']=='node-offline')
    assert offline['state']=='unavailable' and offline['reason_code']=='agent_offline' and offline['selectable'] is False
    host=next(item for item in body['items'] if item['evidence_source']=='host_runtime_metadata')
    assert host['state']=='not_checked' and host['reason_code']=='explicit_detection_required'
    assert host['environment_id'] and host['selectable'] is False and host['sdk_version']==''
    onnx=next(item for item in body['items'] if item['node_id']=='node-onnx' and item['kind']=='onnx')
    assert onnx['state']=='available' and onnx['targets']==['onnx'] and onnx['chip_capabilities']==[]
    assert onnx['selectable'] is True
    reported=client.post('/api/v66/projects/p/conversion-environment/discover',
                         json={'mode':'agent','chip':'rk3588','precision':'fp16'})
    assert [item['node_id'] for item in reported.json()['items']]==['node-a']
    wrong_precision=client.post('/api/v66/projects/p/conversion-environment/discover',
                               json={'mode':'agent','chip':'rk3588','precision':'int8'})
    assert wrong_precision.json()['matched']==0
    second=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'local'})
    assert second.status_code==200 and second.json()['matched']==2
    assert file.read_text(encoding='utf-8')==original
    assert file.stat().st_mtime_ns==before
    assert not (tmp_path/'.cache').exists()


def test_discovery_environment_and_chip_queries_share_same_capability_matrix(client,monkeypatch,tmp_path):
    _setup_resources(tmp_path,monkeypatch)
    agent=client.post('/api/v66/projects/p/conversion-environment/discover',
                      json={'mode':'agent','node_id':'node-a'})
    environment_ref=agent.json()['items'][0]['environment_id']
    assert environment_ref.startswith('agent_env_') and 'node-a' not in environment_ref
    env=client.post('/api/v66/projects/p/conversion-environment/discover',
                    json={'mode':'agent','environment_id':environment_ref})
    assert env.status_code==200
    env_items=env.json()['items']
    assert [item['node_id'] for item in env_items]==['node-a']
    assert env_items[0]['chip_capabilities'][0]['chip']=='rk3588'
    reverse=client.post('/api/v66/projects/p/conversion-environment/discover',
                        json={'mode':'agent','chip':'rk3588'})
    assert [item['node_id'] for item in reverse.json()['items']]==['node-a']
    mismatched=client.post('/api/v66/projects/p/conversion-environment/discover',
                           json={'mode':'agent','chip':'rk3588','precision':'fp32'})
    assert mismatched.json()['matched']==0
    local_chip=client.post('/api/v66/projects/p/conversion-environment/discover',
                           json={'mode':'local','chip':'rk3588','precision':'int8'})
    assert [item['resource_id'] for item in local_chip.json()['items']]==['local-rk']
    wrong=client.post('/api/v66/projects/p/conversion-environment/discover',
                      json={'chip':'rk3576','precision':'fp32'})
    assert wrong.json()['matched']==0


def test_discovery_reports_corrupt_resource_snapshot_without_overwriting_or_dropping_other_sources(client,monkeypatch,tmp_path):
    file=tmp_path/'deploy_resources.json'
    original='{"broken": [not json'
    file.write_text(original,encoding='utf-8')
    before=file.stat().st_mtime_ns
    monkeypatch.setattr(api,'DEPLOY_RESOURCES_FILE',file)
    class EmptyNodes:
        def __init__(self,_repository):pass
        def list_public(self):return []
    monkeypatch.setattr(api,'ServiceNodeRepository',EmptyNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    response=client.post('/api/v66/projects/p/conversion-environment/discover',json={})
    assert response.status_code==200
    body=response.json()
    assert any(failure['code']=='resource_snapshot_unreadable' for failure in body['failures'])
    host=next(item for item in body['items'] if item['evidence_source']=='host_runtime_metadata')
    assert host['state']=='not_checked' and host['selectable'] is False
    assert file.read_text(encoding='utf-8')==original and file.stat().st_mtime_ns==before


@pytest.mark.parametrize('source,broken,code',[
    ('resources','{broken-json','resource_snapshot_unreadable'),
    ('resource_file','{"not":"a resource list"}','invalid_snapshot'),
])
def test_scoped_resource_retry_reports_source_wide_failure_without_resource_id(client,monkeypatch,tmp_path,source,broken,code):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    before=broken.encode()
    file.write_bytes(before)
    response=client.post('/api/v66/projects/p/conversion-environment/discover',
                         json={'source':source,'resource_id':'broken'})
    assert response.status_code==200
    body=response.json()
    assert body['items']==[] and body['matched']==0 and body['total']==0
    assert len(body['failures'])==1
    failure=body['failures'][0]
    assert failure['source']==source and failure['code']==code
    assert 'resource_id' not in failure and 'node_id' not in failure
    assert body['scope']['resources_snapshot']=='unavailable'
    assert body['query']['resource_id']=='broken'
    assert file.read_bytes()==before


def test_local_source_failures_mark_only_affected_scope_unavailable(monkeypatch,tmp_path):
    file=tmp_path/'deploy_resources.json';file.write_text('[]',encoding='utf-8')
    monkeypatch.setenv('MC_CONVERSION_PYTHON_EXECUTABLES','isolated-placeholder')
    monkeypatch.setattr(discovery_module,'_current_host_candidate',
                        lambda now:(_ for _ in ()).throw(RuntimeError('host metadata unavailable')))
    monkeypatch.setattr(discovery_module,'_configured_python_candidates',
                        lambda now:(_ for _ in ()).throw(ValueError('interpreters metadata unavailable')))
    result=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(mode='local',source='local_runtime'),
                                             resources_file=file,node_rows=[])
    failures={item['code'] for item in result['failures']}
    assert {'host_runtime_unreadable','configured_python_metadata_unreadable'}<=failures
    assert result['scope']['local_runtime']=='unavailable'
    assert result['scope']['configured_python']=='unavailable'
    assert result['items']==[] and result['matched']==0


def test_redaction_never_corrupts_structural_enums_when_legacy_key_looks_like_enum(client,monkeypatch,tmp_path):
    file=tmp_path/'deploy_resources.json'
    local={'id':'local-short-key','name':'短旧密钥资源','kind':'rockchip','mode':'local','status':'ready',
           'targets':['rockchip'],'supported_chips':['rk3588'],'supported_precisions':['fp16'],
           'version':'2.3.2','last_checked_at':datetime.now(timezone.utc).isoformat(),'config_revision':'r1',
           'api_key':'available','message':'old failed request with available credential'}
    local['detection_config_key']=resource_configuration_key(local)
    local['detection_environment_fingerprint']=environment_fingerprint(local)
    original=json.dumps([local],ensure_ascii=False)
    file.write_text(original,encoding='utf-8')
    before=file.stat().st_mtime_ns
    monkeypatch.setattr(api,'DEPLOY_RESOURCES_FILE',file)
    class EmptyNodes:
        def __init__(self,_repository):pass
        def list_public(self):return []
    monkeypatch.setattr(api,'ServiceNodeRepository',EmptyNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    response=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'local','resource_id':'local-short-key'})
    assert response.status_code==200
    body=response.json()
    assert body['items'][0]['state']=='available' and body['items'][0]['mode']=='local'
    assert body['items'][0]['display_name']=='短旧密钥资源'
    assert 'available credential' not in response.text and '[redacted] credential' in response.text
    assert body['counts']['available']==1
    assert file.read_text(encoding='utf-8')==original and file.stat().st_mtime_ns==before


def test_host_runtime_metadata_failure_is_partial_and_preserves_other_candidates(client,monkeypatch,tmp_path):
    from platform_core import conversion_environment_discovery as discovery
    file,original,now=_setup_resources(tmp_path,monkeypatch)
    monkeypatch.setattr(discovery,'_current_host_candidate',lambda now: (_ for _ in ()).throw(RuntimeError('metadata corrupt')))
    response=client.post('/api/v66/projects/p/conversion-environment/discover',json={})
    assert response.status_code==200
    body=response.json()
    assert any(failure['code']=='host_runtime_unreadable' for failure in body['failures'])
    assert any(item['resource_id']=='local-rk' for item in body['items'])
    assert any(item['node_id']=='node-a' for item in body['items'])
    assert not any(item['evidence_source']=='host_runtime_metadata' for item in body['items'])
    assert file.read_text(encoding='utf-8')==original and file.stat().st_mtime_ns>=0


def test_explicit_live_remote_discovery_adds_unverified_metadata_candidate_and_isolates_failure(tmp_path):
    file=tmp_path/'deploy_resources.json'
    row={'id':'remote-live','name':'远程元数据读取','kind':'rockchip','mode':'remote','status':'ready',
         'targets':['rockchip'],'supported_chips':['rk3588'],'supported_precisions':['fp16'],
         'version':'2.3.2','last_checked_at':datetime.now(timezone.utc).isoformat(),
         'config_revision':'remote-1','base_url':'http://isolated.invalid','secret_ref':'xjalgo:deploy-resource:remote-live'}
    file.write_text(json.dumps([row]),encoding='utf-8')
    metadata={'ok':True,'read_only':True,'server':'mc-deploy-server','version':'server-42.24.614',
              'config_revision':'r2','observed_at':'2026-12-24T06:00:00Z',
              'environment':{'python_executable':'/remote/venv/python','python_version':'3.10.12','machine':'x86_64','packages':{'rknn-toolkit2':'2.3.2'}}}
    query=ConversionEnvironmentDiscoveryReq(mode='remote',resource_id='remote-live',live_remote=True)
    result=discover_conversion_environments('p',query,resources_file=file,node_rows=[],
                                            remote_metadata_provider=lambda raw:metadata)
    live=[item for item in result['items'] if item['evidence_source']=='remote_runtime_metadata']
    assert len(live)==1 and live[0]['state']=='not_checked' and live[0]['selectable'] is False
    assert result['scope']['live_remote']=='read'
    assert live[0]['targets']==[] and live[0]['chip_capabilities']==[] and live[0]['sdk_version']==''
    assert live[0]['environment_id'].startswith('remote_python_') and '/remote' not in live[0]['environment_id']
    assert '/remote/venv/python' not in json.dumps(result)
    assert 'secret_ref' not in json.dumps(result) and 'xjalgo:deploy-resource' not in json.dumps(result)
    cached=[item for item in result['items'] if item['evidence_source']=='registered_remote_response']
    assert len(cached)==1 and cached[0]['state']=='available'
    failed=discover_conversion_environments('p',query,resources_file=file,node_rows=[],
                                            remote_metadata_provider=lambda raw: (_ for _ in ()).throw(RuntimeError('timeout')))
    assert any(f['code']=='remote_runtime_unreadable' for f in failed['failures'])
    assert failed['scope']['live_remote']=='unavailable'
    assert any(item['resource_id']=='remote-live' and item['state']=='available' for item in failed['items'])
    assert not any(item['evidence_source']=='remote_runtime_metadata' for item in failed['items'])
    incomplete=discover_conversion_environments('p',query,resources_file=file,node_rows=[],
                                                remote_metadata_provider=lambda raw:{'ok':True,'read_only':True,'server':'mc-deploy-server','environment':{}})
    assert any(f['code']=='remote_runtime_unreadable' and '不完整' in f['message'] for f in incomplete['failures'])
    assert incomplete['scope']['live_remote']=='unavailable'
    assert not any(item['evidence_source']=='remote_runtime_metadata' for item in incomplete['items'])
    untrusted={**metadata,'environment':{**metadata['environment'],'packages':{
        'rknn-toolkit2':'2.3.2','unapproved-secret':'remote-injected-value','ultralytics':{'nested':'must-not-leak'}}}}
    sanitized=discover_conversion_environments('p',query,resources_file=file,node_rows=[],
                                               remote_metadata_provider=lambda raw:untrusted)
    live=[item for item in sanitized['items'] if item['evidence_source']=='remote_runtime_metadata']
    assert len(live)==1
    assert 'rknn-toolkit2 2.3.2' in live[0]['reason']
    dumped=json.dumps(sanitized)
    assert 'unapproved-secret' not in dumped and 'remote-injected-value' not in dumped
    assert 'must-not-leak' not in dumped and 'nested' not in dumped


def test_remote_live_metadata_requires_exact_200_and_disables_redirects(monkeypatch):
    calls=[]
    class Response:
        ok=True
        status_code=302
        @property
        def content(self):raise AssertionError('302 body must not be read')
        def iter_content(self,chunk_size):raise AssertionError('302 body must not be streamed')
        def close(self):self.closed=True
    response = Response()
    def fake_get(url,**kwargs):calls.append((url,kwargs));return response
    monkeypatch.setattr(api.requests,'get',fake_get)
    monkeypatch.setattr(api,'_v35_secret_store',lambda:type('Store',(),{'get':lambda self,ref:'fixture-secret'})())
    with pytest.raises(ValueError,match='HTTP 302'):
        api._read_only_remote_conversion_metadata({'base_url':'http://isolated.invalid','secret_ref':'xjalgo:deploy-resource:live'})
    assert len(calls)==1
    assert calls[0][0]=='http://isolated.invalid/api/deploy/discovery'
    assert calls[0][1]['allow_redirects'] is False and calls[0][1]['timeout']==(3,8)
    assert calls[0][1]['stream'] is True
    assert calls[0][1]['headers']['X-API-Key']=='fixture-secret'
    assert response.closed is True


def test_v66_live_remote_route_wires_provider_and_default_issues_no_network_request(client,monkeypatch,tmp_path):
    _setup_resources(tmp_path,monkeypatch)
    class Response:
        ok=True;status_code=200
        payload=b'{"ok":true,"read_only":true,"server":"mc-deploy-server","observed_at":"2026-12-24T06:00:00Z","environment":{"python_executable":"/remote/isolated/python","python_version":"3.10.12","machine":"x86_64","packages":{}}}'
        @property
        def content(self):raise AssertionError('content must not be prefetched')
        def iter_content(self,chunk_size):
            for start in range(0,len(self.payload),chunk_size):yield self.payload[start:start+chunk_size]
        def close(self):self.closed=True
    calls=[]
    def fake_get(url,**kwargs):calls.append((url,kwargs));return Response()
    monkeypatch.setattr(api.requests,'get',fake_get)
    monkeypatch.setattr(api,'_v35_secret_store',lambda:type('Store',(),{'get':lambda self,ref:'fixture-remote-key'})())
    offline=client.post('/api/v66/projects/p/conversion-environment/discover',
                        json={'mode':'remote','resource_id':'remote-old'})
    assert offline.status_code==200 and calls==[]
    assert not any(item['evidence_source']=='remote_runtime_metadata' for item in offline.json()['items'])
    live=client.post('/api/v66/projects/p/conversion-environment/discover',
                     json={'mode':'remote','resource_id':'remote-old','live_remote':True})
    assert live.status_code==200 and len(calls)==1, live.json()['failures']
    assert calls[0][0]=='http://old.invalid:8030/api/deploy/discovery'
    assert calls[0][1]['allow_redirects'] is False and calls[0][1]['timeout']==(3,8)
    assert calls[0][1]['stream'] is True
    assert calls[0][1]['headers']['X-API-Key']=='fixture-remote-key'
    body=live.json()
    meta=[item for item in body['items'] if item['evidence_source']=='remote_runtime_metadata']
    assert len(meta)==1 and meta[0]['state']=='not_checked' and meta[0]['selectable'] is False
    assert meta[0]['environment_id'].startswith('remote_python_') and '/remote' not in meta[0]['environment_id']
    assert 'fixture-remote-key' not in live.text and 'xjalgo:deploy-resource:remote-old' not in live.text


def test_remote_live_metadata_rejects_oversized_body_and_wrong_server_identity(monkeypatch):
    monkeypatch.setattr(api,'_v35_secret_store',lambda:type('Store',(),{'get':lambda self,ref:'fixture-secret'})())
    class Response:
        ok=True;status_code=200
        def __init__(self,body,payload):self.body=body;self.payload=payload;self.closed=False
        @property
        def content(self):raise AssertionError('content must not be prefetched')
        def iter_content(self,chunk_size):
            for start in range(0,len(self.body),chunk_size):yield self.body[start:start+chunk_size]
        def close(self):self.closed=True
    row={'base_url':'http://isolated.invalid','secret_ref':'xjalgo:deploy-resource:live'}
    oversized = Response(b'x'*65537,{'ok':True,'read_only':True,'server':'mc-deploy-server'})
    monkeypatch.setattr(api.requests,'get',lambda url,**kwargs:oversized)
    with pytest.raises(ValueError,match='过大'):
        api._read_only_remote_conversion_metadata(row)
    assert oversized.closed is True
    monkeypatch.setattr(api.requests,'get',lambda url,**kwargs:Response(b'{}',{'ok':True,'read_only':True,'server':'not-the-approved-server'}))
    with pytest.raises(ValueError,match='身份或格式无效'):
        api._read_only_remote_conversion_metadata(row)


def test_live_remote_request_scope_is_filtered_before_calling_provider(tmp_path,monkeypatch):
    file,original,_=_setup_resources(tmp_path,monkeypatch)
    rows=json.loads(file.read_text(encoding='utf-8'))
    second={**rows[1],'id':'remote-two','name':'第二个远程资源','base_url':'http://two.invalid:8030','secret_ref':'xjalgo:deploy-resource:remote-two'}
    file.write_text(json.dumps([second,*rows],ensure_ascii=False),encoding='utf-8')
    metadata={'ok':True,'read_only':True,'server':'mc-deploy-server','environment':{
        'python_executable':'/remote/venv/python','python_version':'3.10.12','machine':'x86_64','packages':{}}}
    calls=[]
    def provider(row):calls.append(row['id']);return metadata
    def discover(query):return discover_conversion_environments('p',query,resources_file=file,node_rows=[],
                                                               remote_metadata_provider=provider)
    discover(ConversionEnvironmentDiscoveryReq(mode='local',live_remote=True));assert calls==[]
    discover(ConversionEnvironmentDiscoveryReq(mode='agent',live_remote=True));assert calls==[]
    discover(ConversionEnvironmentDiscoveryReq(mode='remote',resource_id='remote-two',live_remote=True));assert calls==['remote-two']
    calls.clear();discover(ConversionEnvironmentDiscoveryReq(mode='remote',chip='rk3588',live_remote=True));assert calls==[]


def test_local_or_agent_discovery_never_calls_node_registry_and_registry_failure_is_partial(client,monkeypatch,tmp_path):
    _setup_resources(tmp_path,monkeypatch)
    class RaisingRepository:
        def __init__(self,_repository):raise RuntimeError('isolated node registry unavailable')
    monkeypatch.setattr(api,'ServiceNodeRepository',RaisingRepository)
    local=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'local'})
    assert local.status_code==200 and local.json()['matched']==2
    assert not any(f['source']=='agent_registry' for f in local.json()['failures'])
    agent=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent'})
    assert agent.status_code==200
    assert any(f['code']=='agent_registry_unreadable' for f in agent.json()['failures'])
    assert any(item['evidence_source']=='host_runtime_metadata' for item in agent.json()['items']) is False
    assert any(item['evidence_source']=='host_runtime_metadata' for item in local.json()['items'])
    local_only=client.post('/api/v66/projects/p/conversion-environment/discover',json={'source':'local_runtime'})
    assert local_only.status_code==200
    assert any(item['evidence_source']=='host_runtime_metadata' for item in local_only.json()['items'])
    assert not any(f['source'] in {'agent','agent_registry'} for f in local_only.json()['failures'])
    resources_only=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'remote','source':'resources'})
    assert resources_only.status_code==200
    assert not any(f['source'] in {'agent','agent_registry'} for f in resources_only.json()['failures'])
    registry_retry=client.post('/api/v66/projects/p/conversion-environment/discover',json={'source':'agent_registry'})
    assert any(f['source']=='agent_registry' and f['code']=='agent_registry_unreadable' for f in registry_retry.json()['failures'])
    agent_retry=client.post('/api/v66/projects/p/conversion-environment/discover',json={'source':'agent'})
    assert any(f['source']=='agent' and f['code']=='agent_registry_unreadable' for f in agent_retry.json()['failures'])


def test_agent_candidates_use_reported_precision_per_chip_and_expire_old_reports():
    now=datetime.now(timezone.utc)
    def node(**rknn):
        return {'node_id':'n-perf','display_name':'隔离节点','online':True,'last_heartbeat_at':now.isoformat(),
                'effective_capabilities':['conversion.rknn'],'runtime':{'rknn_toolkit2':{
                    'available':True,'version':'2.3.2','supported_chips':['rk3588'],**rknn}}}
    items,failures=_agent_candidates([node(supported_precisions=['fp16'],checked_at=now.isoformat())],now)
    assert failures==[] and len(items)==1
    assert items[0]['state']=='available' and items[0]['selectable'] is True
    assert items[0]['chip_capabilities'][0]['precisions']==['fp16']
    expired,_=_agent_candidates([node(supported_precisions=['fp16'],checked_at='2022-01-01T00:00:00Z')],now)
    assert expired[0]['state']=='expired' and expired[0]['reason_code']=='agent_report_expired' and expired[0]['selectable'] is False
    invalid,_=_agent_candidates([node(supported_precisions=['fp16'],checked_at='not-a-time')],now)
    assert invalid[0]['state']=='not_checked' and invalid[0]['reason_code']=='agent_report_time_missing'
    missing,_=_agent_candidates([node(checked_at=now.isoformat())],now)
    assert missing[0]['state']=='not_checked' and missing[0]['reason_code']=='precision_not_reported' and missing[0]['selectable'] is False
    matrix_node={**node(checked_at=now.isoformat()),
        'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','supported_chips':['rk3588','rk3576'],
            'chip_capabilities':{'rk3588':{'precisions':['int8']},'rk3576':{'precisions':['fp16','int8']}}}}}
    matrix,_=_agent_candidates([matrix_node],now)
    caps={cap['chip']:cap['precisions'] for cap in matrix[0]['chip_capabilities']}
    assert caps=={'rk3588':['int8'],'rk3576':['fp16','int8']}
    newer_node=json.loads(json.dumps(matrix_node));newer_node['runtime']['rknn_toolkit2']['version']='2.3.3'
    newer_items,_=_agent_candidates([newer_node],now)
    assert newer_items[0]['candidate_id']!=matrix[0]['candidate_id']
    ambiguous_node=node(supported_precisions=['fp16','int8'],checked_at=now.isoformat())
    ambiguous_node['runtime']['rknn_toolkit2']['supported_chips']=['rk3588','rk3576']
    ambiguous,_=_agent_candidates([ambiguous_node],now)
    assert ambiguous[0]['state']=='not_checked' and ambiguous[0]['reason_code']=='precision_not_reported'
    assert ambiguous[0]['selectable'] is False and all(cap['precisions']==[] for cap in ambiguous[0]['chip_capabilities'])
    missing_version,_=_agent_candidates([node(checked_at=now.isoformat(),version='',supported_precisions=['fp16'])],now)
    assert missing_version[0]['state']=='not_checked' and missing_version[0]['reason_code']=='sdk_version_missing'
    assert missing_version[0]['selectable'] is False


@pytest.mark.parametrize('matrix',[{},None,[], 'corrupt', {'rk3568':None}, {'rk3568':{'precisions':None}},
    {'RK3568':{'precisions':['fp16']},'rk3568':{'precisions':['int8']}}])
def test_declared_empty_or_corrupt_rknn_matrix_never_falls_back_to_tool_precision(client,monkeypatch,tmp_path,matrix):
    now=datetime.now(timezone.utc)
    node={'node_id':'matrix-gap','display_name':'矩阵缺口节点','online':True,'connection_mode':'agent',
        'last_heartbeat_at':now.isoformat(),'effective_capabilities':['conversion.rknn'],
        'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':now.isoformat(),
            'supported_chips':['rk3568'],'supported_precisions':['fp16','int8'],'chip_capabilities':matrix}}}
    items,_=_agent_candidates([node],now)
    rknn=next(item for item in items if item['kind']=='rockchip')
    assert rknn['state']=='not_checked' and rknn['selectable'] is False
    assert rknn['chip_capabilities'][0]['precisions']==[]
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [json.loads(json.dumps(node))]
    monkeypatch.setattr(api,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    checked=api._detect_agent_deploy_resource({'id':'agent-matrix-gap','kind':'rockchip','mode':'agent','status':'unchecked'})
    assert checked['status']=='missing' and checked['supported_chips']==[] and checked['chip_capabilities']=={}
    from platform_core import conversion_management_service as management_service
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    monkeypatch.setattr(api,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(management_service,'ServiceNodeRepository',FakeNodes)
    candidate=next(item for item in client.post('/api/v66/projects/p/conversion-environment/discover',
        json={'mode':'agent','kind':'rockchip'}).json()['items'] if item['kind']=='rockchip')
    assert candidate['selectable'] is False
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    rejected=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},
                         json={'name':'显式坏矩阵不得保存','kind':'rockchip','mode':'agent'})
    assert rejected.status_code==409 and file.read_bytes()==before and file.stat().st_mtime_ns==mtime


def test_rknn_matrix_keys_are_normalized_for_discovery_and_formal_detection(monkeypatch):
    now=datetime.now(timezone.utc)
    node={'node_id':'matrix-key','display_name':'规范化矩阵节点','online':True,'connection_mode':'agent',
        'last_heartbeat_at':now.isoformat(),'effective_capabilities':['conversion.rknn'],
        'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':now.isoformat(),
            'supported_chips':[' rk3568 '],'supported_precisions':['fp16'],
            'chip_capabilities':{' RK3568 ':{'precisions':['fp16']}}}}}
    items,_=_agent_candidates([node],now)
    rknn=next(item for item in items if item['kind']=='rockchip')
    assert rknn['state']=='available' and rknn['selectable'] is True
    assert rknn['chip_capabilities']==[{'chip':'rk3568','precisions':['fp16'],'evidence_source':'agent_report'}]
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [json.loads(json.dumps(node))]
    monkeypatch.setattr(api,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    checked=api._detect_agent_deploy_resource({'id':'agent-matrix-key','kind':'rockchip','mode':'agent','status':'unchecked'})
    assert checked['status']=='ready' and checked['supported_chips']==['rk3568']
    assert checked['chip_capabilities']=={'rk3568':{'precisions':['fp16']}}


def test_onnx_agent_freshness_is_independent_of_rknn_probe_timestamp():
    now=datetime.now(timezone.utc)
    def node(rknn_at=None,runtime_at=None):
        return {'node_id':'n-both','display_name':'双工具节点','online':True,'last_heartbeat_at':now.isoformat(),
            'effective_capabilities':['conversion','conversion.rknn'],
            'runtime':{'checked_at':runtime_at if runtime_at is not None else now.isoformat(),
                'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':rknn_at if rknn_at is not None else now.isoformat(),
                    'supported_chips':['rk3588'],'supported_precisions':['fp16']}}}
    def states(value):
        items,_=_agent_candidates([value],now)
        return {item['kind']:item for item in items}
    both=states(node(rknn_at='2000-01-01T00:00:00+00:00'))
    assert both['rockchip']['state']=='expired' and both['onnx']['state']=='available'
    reverse=states(node(runtime_at='2000-01-01T00:00:00+00:00'))
    assert reverse['onnx']['state']=='expired' and reverse['rockchip']['state']=='available'
    without_rknn=node(rknn_at='2000-01-01T00:00:00+00:00')
    del without_rknn['runtime']['rknn_toolkit2']
    assert states(without_rknn)['onnx']['state']=='available'
    invalid_time=states({**node(),'runtime':{**node()['runtime'],'checked_at':'not-a-time'}})
    assert invalid_time['onnx']['state']=='not_checked' and invalid_time['onnx']['reason_code']=='agent_report_time_missing'


def test_resource_discovery_state_matches_authoritative_time_error_and_capability_evidence():
    now=datetime.now(timezone.utc)
    def row(**changes):
        base={'id':'local-evidence','kind':'rockchip','mode':'local','status':'ready','targets':['rockchip'],
              'supported_chips':['rk3588'],'supported_precisions':['fp16'],'version':'2.3.2',
              'last_checked_at':now.isoformat(),'config_revision':'r1'}
        base.update(changes);base['detection_config_key']=resource_configuration_key(base)
        base['detection_environment_fingerprint']=environment_fingerprint(base)
        return base
    assert _from_resource(row(),now)['state']=='available'
    invalid=_from_resource(row(last_checked_at='invalid-time'),now)
    assert invalid['state']=='not_checked' and invalid['reason_code']=='checked_time_invalid'
    failed=_from_resource(row(detection_error='isolated SDK probe failed'),now)
    assert failed['state']=='failed' and failed['reason_code']=='detection_failed' and 'isolated SDK probe failed' in failed['reason']
    missing_chips=_from_resource(row(supported_chips=[]),now)
    assert missing_chips['state']=='not_checked' and missing_chips['reason_code']=='capability_evidence_incomplete'
    missing_version=_from_resource(row(version=''),now)
    assert missing_version['state']=='not_checked' and missing_version['reason_code']=='capability_evidence_incomplete'
    ascend=_from_resource(row(kind='ascend',targets=['ascend'],detected_soc_versions=['Ascend310P3'],
                              supported_chips=[],supported_precisions=[],version='7.0'),now)
    assert ascend['state']=='available'
    assert [(cap['chip'],cap['precisions']) for cap in ascend['chip_capabilities']]==[('Ascend310P3',['fp16','fp32'])]
    ascend_fp16=_from_resource(row(kind='ascend',targets=['ascend'],detected_soc_versions=['Ascend310P3'],
                                    supported_chips=[],supported_precisions=['fp16'],version='7.0'),now)
    assert ascend_fp16['state']=='available'
    assert [(cap['chip'],cap['precisions']) for cap in ascend_fp16['chip_capabilities']]==[('Ascend310P3',['fp16'])]
    multi=_from_resource(row(supported_chips=['rk3588','rk3576'],supported_precisions=['fp16','int8']),now)
    assert multi['state']=='not_checked' and multi['reason_code']=='capability_evidence_incomplete'
    assert [(cap['chip'],cap['precisions']) for cap in multi['chip_capabilities']]==[('rk3588',[]),('rk3576',[])]
    explicit=_from_resource(row(supported_chips=['rk3588','rk3576'],supported_precisions=['fp16','int8'],
                               chip_capabilities={'rk3588':{'precisions':['fp16']},'rk3576':{'precisions':['int8']}}),now)
    assert explicit['state']=='available'
    assert [(cap['chip'],cap['precisions']) for cap in explicit['chip_capabilities']]==[('rk3588',['fp16']),('rk3576',['int8'])]
    sophon=_from_resource(row(kind='sophon',targets=['sophon'],supported_chips=['bm1688'],supported_precisions=['fp16'],
                              version='1.30.2',sophon_probe={'available':True,'version':'1.30.2',
                              'supported_chips':['bm1688'],'supported_precisions':['fp16']}),now)
    assert sophon['state']=='available'
    assert [(cap['chip'],cap['precisions']) for cap in sophon['chip_capabilities']]==[('bm1688',['fp16'])]


def test_agent_resource_detection_honors_explicit_fp16_only_precision(monkeypatch):
    from datetime import datetime, timezone
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [{'node_id':'node-fp16','display_name':'仅FP16节点','connection_mode':'agent',
            'online':True,'effective_capabilities':['conversion.rknn'],'build_id':'b1',
            'last_heartbeat_at':datetime.now(timezone.utc).isoformat(),
            'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','supported_chips':['rk3588'],'supported_precisions':['fp16']}}}]
    monkeypatch.setattr(api,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    checked=api._detect_agent_deploy_resource({'kind':'rockchip','mode':'agent'})
    assert checked['status']=='ready' and checked['supported_precisions']==['fp16']
    assert checked['supported_chips']==['rk3588']
    assert checked['agent_nodes'][0]['supported_precisions']==['fp16']
    assert checked['agent_nodes'][0]['supported_precisions_evidence']=='agent_report'


def test_v39_resource_update_if_match_rejects_stale_revision_without_writing(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    assert client.get('/api/v39/deploy/resources?detect_missing=false').status_code==200
    before=file.read_bytes()
    payload={'name':'备注更新','kind':'rockchip','mode':'remote','base_url':'http://old.invalid:8030'}
    stale=client.put('/api/v39/deploy/resources/remote-old',headers={'If-Match':'older-revision'},json=payload)
    assert stale.status_code==409 and '未写入本次修改' in stale.json()['detail']
    assert file.read_bytes()==before
    current=client.put('/api/v39/deploy/resources/remote-old',headers={'If-Match':'rem-1'},json=payload)
    assert current.status_code==200 and current.json()['name']=='备注更新'
    saved=next(row for row in json.loads(file.read_text(encoding='utf-8')) if row['id']=='remote-old')
    assert saved['name']=='备注更新' and saved['config_revision']=='rem-1'


def test_v39_update_with_discovery_candidate_revalidates_fresh_evidence(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    stored=json.loads(file.read_text(encoding='utf-8'))
    row=next(item for item in stored if item['id']=='local-rk')
    row.pop('api_key',None)
    file.write_text(json.dumps(stored,ensure_ascii=False),encoding='utf-8')
    candidate=client.post('/api/v66/projects/p/conversion-environment/discover',
                          json={'mode':'local','resource_id':'local-rk'}).json()['items'][0]
    assert candidate['state']=='available' and candidate['selectable'] is True
    payload={key:row.get(key,'') for key in ('name','kind','mode','base_url','api_key','python_path','ultralytics_python',
        'paddledet_dir','paddle2onnx_path','tool_root','trtexec_path','atc_path','env_script','remark')}
    payload['name']='经发现证据重核后的备注'
    before=file.read_bytes()
    wrong=client.put('/api/v39/deploy/resources/local-rk',headers={'If-Match':row['config_revision'],
        'X-Conversion-Discovery-Candidate':'ce_wrong_candidate'},json=payload)
    assert wrong.status_code==409 and file.read_bytes()==before
    changed={**payload,'python_path':'/changed/python'}
    stale=client.put('/api/v39/deploy/resources/local-rk',headers={'If-Match':row['config_revision'],
        'X-Conversion-Discovery-Candidate':candidate['candidate_id']},json=changed)
    assert stale.status_code==409 and '配置变更不能沿用' in stale.json()['detail'] and file.read_bytes()==before
    no_revision=client.put('/api/v39/deploy/resources/local-rk',
        headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},json=payload)
    assert no_revision.status_code==409 and '必须同时携带资源配置版本' in no_revision.json()['detail']
    assert file.read_bytes()==before


    good=client.put('/api/v39/deploy/resources/local-rk',headers={'If-Match':row['config_revision'],
        'X-Conversion-Discovery-Candidate':candidate['candidate_id']},json=payload)
    assert good.status_code==200 and good.json()['name']=='经发现证据重核后的备注'
    stored=json.loads(file.read_text(encoding='utf-8'))
    local=next(item for item in stored if item['id']=='local-rk')
    local['last_checked_at']='2000-01-01T00:00:00+00:00'
    file.write_text(json.dumps(stored,ensure_ascii=False),encoding='utf-8')
    before=file.read_bytes()
    expired=client.put('/api/v39/deploy/resources/local-rk',headers={'If-Match':row['config_revision'],
        'X-Conversion-Discovery-Candidate':candidate['candidate_id']},json={**payload,'name':'过期证据不得保存'})
    assert expired.status_code==409 and '证据已失效或身份不符' in expired.json()['detail']
    assert file.read_bytes()==before


def test_v39_update_rejections_do_not_migrate_legacy_inline_key(client,monkeypatch,tmp_path):
    file,original,_=_setup_resources(tmp_path,monkeypatch)
    rows=json.loads(file.read_text(encoding='utf-8'))
    next(item for item in rows if item['id']=='local-rk').pop('api_key',None)
    rows.append({'id':'remote-legacy-inline','name':'旧内联远程资源','kind':'rockchip','mode':'remote',
                 'status':'unchecked','base_url':'http://legacy-inline.invalid:8030',
                 'api_key':'legacy-remote-inline-must-migrate','config_revision':'inline-1'})
    file.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    class CountingStore(MemorySecretStore):
        def __init__(self):super().__init__();self.set_calls=0
        def set(self,reference,value):self.set_calls+=1;super().set(reference,value)
    secrets=CountingStore();monkeypatch.setattr(api,'MODEL_SECRET_STORE',secrets)
    saves=[];original_save=api._save_deploy_resources
    def counting_save(items):saves.append(len(items));return original_save(items)
    monkeypatch.setattr(api,'_save_deploy_resources',counting_save)
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    payload={'name':'拒绝不得写入','kind':'rockchip','mode':'local','python_path':'/isolated/venv/python'}
    no_match=client.put('/api/v39/deploy/resources/local-rk',
                        headers={'X-Conversion-Discovery-Candidate':'any-candidate'},json=payload)
    stale=client.put('/api/v39/deploy/resources/local-rk',
                      headers={'If-Match':'stale-revision'},json=payload)
    wrong=client.put('/api/v39/deploy/resources/local-rk',
                     headers={'If-Match':'loc-1','X-Conversion-Discovery-Candidate':'ce_wrong'},json=payload)
    missing=client.put('/api/v39/deploy/resources/no-such-resource',json=payload)
    assert [no_match.status_code,stale.status_code,wrong.status_code,missing.status_code]==[409,409,409,404]
    assert file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]
    assert next(item for item in json.loads(file.read_text(encoding='utf-8')) if item['id']=='remote-legacy-inline')['api_key']=='legacy-remote-inline-must-migrate'
    accepted_payload={'name':'旧内联远程手工更新','kind':'rockchip','mode':'remote',
                      'base_url':'http://legacy-inline.invalid:8030','remark':'合法手工编辑触发原有迁移'}
    accepted=client.put('/api/v39/deploy/resources/remote-legacy-inline',headers={'If-Match':'inline-1'},json=accepted_payload)
    assert accepted.status_code==200 and secrets.set_calls==1 and saves
    migrated=json.loads(file.read_text(encoding='utf-8'))
    persisted=next(item for item in migrated if item['id']=='remote-legacy-inline')
    assert 'api_key' not in persisted and persisted['secret_ref']
    assert secrets.get(persisted['secret_ref'])=='legacy-remote-inline-must-migrate'
    assert persisted['remark']=='合法手工编辑触发原有迁移'


@pytest.mark.parametrize('changed',['version','precision'])
def test_discovery_candidate_id_binds_observation_not_only_resource_location(client,monkeypatch,tmp_path,changed):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    rows=json.loads(file.read_text(encoding='utf-8'))
    local=next(item for item in rows if item['id']=='local-rk')
    local.pop('api_key',None)
    file.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    old=client.post('/api/v66/projects/p/conversion-environment/discover',
                    json={'mode':'local','resource_id':'local-rk'}).json()['items'][0]
    assert old['selectable'] is True and old['state']=='available'
    if changed=='version':
        local['version']='2.3.3'
    else:
        local['supported_precisions']=['fp16']
    file.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    before=file.read_bytes()
    refreshed=client.post('/api/v66/projects/p/conversion-environment/discover',
                          json={'mode':'local','resource_id':'local-rk'}).json()['items'][0]
    assert refreshed['selectable'] is True and refreshed['state']=='available'
    assert refreshed['candidate_id']!=old['candidate_id']
    payload={key:local.get(key,'') for key in ('name','kind','mode','base_url','api_key','python_path','ultralytics_python',
        'paddledet_dir','paddle2onnx_path','tool_root','trtexec_path','atc_path','env_script','remark')}
    payload['remark']='旧观测不得沿用保存'
    stale=client.put('/api/v39/deploy/resources/local-rk',
                      headers={'If-Match':local['config_revision'],'X-Conversion-Discovery-Candidate':old['candidate_id']},json=payload)
    assert stale.status_code==409 and '证据已失效或身份不符' in stale.json()['detail']
    assert file.read_bytes()==before
    control=client.put('/api/v39/deploy/resources/local-rk',
                       headers={'If-Match':local['config_revision'],'X-Conversion-Discovery-Candidate':refreshed['candidate_id']},json=payload)
    assert control.status_code==200 and control.json()['remark']=='旧观测不得沿用保存'


def test_candidate_observation_changed_before_lock_entry_is_rejected_without_write(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    rows=json.loads(file.read_text(encoding='utf-8'))
    local=next(item for item in rows if item['id']=='local-rk')
    local.pop('api_key',None)
    file.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    old=client.post('/api/v66/projects/p/conversion-environment/discover',
                    json={'mode':'local','resource_id':'local-rk'}).json()['items'][0]
    original_lock=api._DEPLOY_RESOURCES_WRITE_LOCK
    locked={'bytes':None}
    class MutateBeforeLock:
        entered=False
        def __enter__(self):
            if not self.entered:
                self.entered=True
                current=json.loads(file.read_text(encoding='utf-8'))
                next(item for item in current if item['id']=='local-rk')['version']='2.3.4'
                file.write_text(json.dumps(current,ensure_ascii=False),encoding='utf-8')
                locked['bytes']=file.read_bytes()
            return original_lock.__enter__()
        def __exit__(self,*args):
            return original_lock.__exit__(*args)
    monkeypatch.setattr(api,'_DEPLOY_RESOURCES_WRITE_LOCK',MutateBeforeLock())
    payload={key:local.get(key,'') for key in ('name','kind','mode','base_url','api_key','python_path','ultralytics_python',
        'paddledet_dir','paddle2onnx_path','tool_root','trtexec_path','atc_path','env_script','remark')}
    payload['remark']='等待写锁期间刷新不得保存'
    stale=client.put('/api/v39/deploy/resources/local-rk',
                      headers={'If-Match':'loc-1','X-Conversion-Discovery-Candidate':old['candidate_id']},json=payload)
    assert stale.status_code==409 and '证据已失效或身份不符' in stale.json()['detail']
    assert locked['bytes'] and file.read_bytes()==locked['bytes']


def test_v39_create_with_discovery_candidate_revalidates_before_writing(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    from platform_core import conversion_management_service as management_service
    from types import SimpleNamespace
    stamp=datetime.now(timezone.utc).isoformat()
    class ServiceNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [{'node_id':'node-a','display_name':'节点甲','connection_mode':'agent',
            'online':True,'effective_capabilities':['conversion.rknn'],'last_heartbeat_at':stamp,
            'runtime':{'rknn_toolkit2':{'available':True,'version':'2.3.2','supported_chips':['rk3588'],
                'supported_precisions':['fp16']}}}]
    monkeypatch.setattr(management_service,'ServiceNodeRepository',ServiceNodes)
    monkeypatch.setattr(api,'ServiceNodeRepository',ServiceNodes)
    listed=client.get('/api/v39/deploy/resources?detect_missing=false').json()['items']
    row=next(item for item in listed if item['id']=='local-rk')
    row.pop('api_key',None)
    stored=json.loads(file.read_text(encoding='utf-8'))
    local_stored=next(item for item in stored if item['id']=='local-rk')
    local_stored.pop('api_key',None)
    local_stored['last_checked_at']=stamp
    from platform_core.conversion_resource_detection import resource_configuration_key, environment_fingerprint
    local_stored['detection_config_key']=resource_configuration_key(local_stored)
    local_stored['detection_environment_fingerprint']=environment_fingerprint(local_stored)
    file.write_text(json.dumps(stored,ensure_ascii=False),encoding='utf-8')
    discovery=client.post('/api/v66/projects/p/conversion-environment/discover',
                          json={'mode':'agent','kind':'rockchip'})
    assert discovery.status_code==200,discovery.text
    found=discovery.json()['items']
    candidate=next(item for item in found if item['node_id']=='node-a' and item['state']=='available')
    assert candidate['selectable'] is True
    payload={'name':'Agent发现新建','kind':'rockchip','mode':'agent'}
    before=file.read_bytes()
    local_candidate=client.post('/api/v66/projects/p/conversion-environment/discover',
                                json={'mode':'local','resource_id':'local-rk'}).json()['items'][0]
    assert local_candidate['selectable'] is True and local_candidate['resource_id']=='local-rk'
    duplicate=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':local_candidate['candidate_id']},
                          json={'name':'不得重复登记','kind':'rockchip','mode':'local'})
    assert duplicate.status_code==409 and file.read_bytes()==before
    wrong=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':'ce_wrong'},json=payload)
    assert wrong.status_code==409 and '证据已失效' in wrong.json()['detail'] and file.read_bytes()==before
    good=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},json=payload)
    assert good.status_code==200 and good.json()['name']=='Agent发现新建'
    assert good.json()['mode']=='agent' and 'node_id' not in good.json()
    assert len(json.loads(file.read_text(encoding='utf-8')))==4
    class RaiseNodes:
        def __init__(self,_repository):raise RuntimeError('isolated registry unavailable')
    monkeypatch.setattr(management_service,'ServiceNodeRepository',RaiseNodes)
    before=file.read_bytes()
    unavailable=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},
                            json={**payload,'name':'不应写入的Agent资源'})
    assert unavailable.status_code==409 and '无法核验Agent节点发现证据' in unavailable.json()['detail']
    assert file.read_bytes()==before


def test_v39_create_candidate_is_bound_to_agent_environment_and_rechecked(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    from platform_core import conversion_management_service as management_service
    stamp=datetime.now(timezone.utc).isoformat()
    nodes=_post_agent_nodes(checked_at=stamp)
    class ServiceNodes:
        def __init__(self,_repository):pass
        def list_public(self):return json.loads(json.dumps(nodes))
    monkeypatch.setattr(management_service,'ServiceNodeRepository',ServiceNodes)
    monkeypatch.setattr(api,'ServiceNodeRepository',ServiceNodes)
    secrets,saves=_install_agent_write_counter(api,monkeypatch)
    old=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent','kind':'rockchip'}).json()['items'][0]
    assert old['selectable'] is True and old['environment_id']
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    nodes[0]['runtime']['environment_id']='env-b'
    payload={'name':'环境变化后旧候选不应新建','kind':'rockchip','mode':'agent'}
    stale=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':old['candidate_id']},json=payload)
    assert stale.status_code==409 and file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]
    refreshed=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent','kind':'rockchip'}).json()['items'][0]
    assert refreshed['selectable'] is True and refreshed['environment_id']!=old['environment_id']
    assert refreshed['candidate_id']!=old['candidate_id']
    good=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':refreshed['candidate_id']},json=payload)
    assert good.status_code==200 and len(json.loads(file.read_text(encoding='utf-8')))==4


def test_v39_create_onnx_candidate_is_bound_to_agent_environment_and_rechecked(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    from platform_core import conversion_management_service as management_service
    nodes=_post_agent_nodes(checked_at=datetime.now(timezone.utc).isoformat())
    nodes[0]['effective_capabilities']=['conversion','conversion.rknn']
    class ServiceNodes:
        def __init__(self,_repository):pass
        def list_public(self):return json.loads(json.dumps(nodes))
    monkeypatch.setattr(management_service,'ServiceNodeRepository',ServiceNodes)
    monkeypatch.setattr(api,'ServiceNodeRepository',ServiceNodes)
    old=next(item for item in client.post('/api/v66/projects/p/conversion-environment/discover',
               json={'mode':'agent','kind':'onnx'}).json()['items'] if item['kind']=='onnx')
    assert old['selectable'] is True and old['environment_id']
    before=file.read_bytes()
    nodes[0]['runtime']['environment_id']='env-onnx-b'
    stale=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':old['candidate_id']},
                      json={'name':'旧ONNX候选不得新建','kind':'onnx','mode':'agent'})
    assert stale.status_code==409 and file.read_bytes()==before
    refreshed=next(item for item in client.post('/api/v66/projects/p/conversion-environment/discover',
                    json={'mode':'agent','kind':'onnx'}).json()['items'] if item['kind']=='onnx')
    assert refreshed['selectable'] is True and refreshed['candidate_id']!=old['candidate_id']
    assert refreshed['environment_id']!=old['environment_id']
    good=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':refreshed['candidate_id']},
                     json={'name':'新ONNX候选允许新建','kind':'onnx','mode':'agent'})
    assert good.status_code==200 and good.json()['kind']=='onnx'
    assert len(json.loads(file.read_text(encoding='utf-8')))==4


def test_v39_create_agent_connection_mode_change_uses_real_registry_and_rejects_old_candidates(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    repository,nodes,token,runtime=_real_agent_registry(tmp_path,monkeypatch)
    old_onnx=_one_candidate(client,'onnx');old_rknn=_one_candidate(client,'rockchip')
    assert old_onnx['selectable'] is True and old_rknn['selectable'] is True
    updated=nodes.update('real-agent',{'connection_mode':'local'})
    assert updated['connection_mode']=='local' and nodes.get_public('real-agent')['connection_mode']=='local'
    for kind in ('onnx','rockchip'):
        current=client.post('/api/v66/projects/p/conversion-environment/discover',
                            json={'mode':'agent','kind':kind}).json()
        assert not any(item['source']=='agent' and item['kind']==kind for item in current['items'])
    secrets,saves=_install_agent_write_counter(api,monkeypatch)
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    for kind,old in [('onnx',old_onnx),('rockchip',old_rknn)]:
        response=client.post('/api/v39/deploy/resources',
                             headers={'X-Conversion-Discovery-Candidate':old['candidate_id']},
                             json={'name':'位置改为local后旧Agent头不得新建','kind':kind,'mode':'agent'})
        assert response.status_code==409 and file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]
    local=client.post('/api/v66/projects/p/conversion-environment/discover',
                      json={'mode':'local','kind':'rockchip'}).json()
    assert any(item['source']=='local' and item['resource_id']=='local-rk' for item in local['items'])


def test_v39_create_agent_candidate_tracks_actual_toolchain_interpreters_not_raw_paths(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    repository,nodes,token,runtime=_real_agent_registry(tmp_path,monkeypatch,with_checked_at=True)
    old_onnx=_one_candidate(client,'onnx');old_rknn=_one_candidate(client,'rockchip')
    before=file.read_bytes()
    changed=json.loads(json.dumps(runtime));changed['rknn_toolkit2']['python_executable']='/isolated/rknn/py-b'
    nodes.heartbeat('real-agent',token,{'reported_capabilities':['conversion','conversion.rknn'],'runtime':changed})
    new_rknn=_one_candidate(client,'rockchip');new_onnx=_one_candidate(client,'onnx')
    assert new_rknn['environment_id']!=old_rknn['environment_id'] and new_rknn['candidate_id']!=old_rknn['candidate_id']
    assert new_onnx['candidate_id']==old_onnx['candidate_id']
    stale=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':old_rknn['candidate_id']},
                      json={'name':'旧RKNN解释器候选不得新建','kind':'rockchip','mode':'agent'})
    assert stale.status_code==409 and file.read_bytes()==before
    fresh=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':new_rknn['candidate_id']},
                      json={'name':'新RKNN解释器候选','kind':'rockchip','mode':'agent'})
    assert fresh.status_code==200
    changed2=json.loads(json.dumps(changed));changed2['python_executable']='/isolated/onnx/py-b'
    nodes.heartbeat('real-agent',token,{'reported_capabilities':['conversion','conversion.rknn'],'runtime':changed2})
    newer_onnx=_one_candidate(client,'onnx');same_rknn=_one_candidate(client,'rockchip')
    assert newer_onnx['environment_id']!=old_onnx['environment_id'] and newer_onnx['candidate_id']!=old_onnx['candidate_id']
    assert same_rknn['candidate_id']==new_rknn['candidate_id']
    stale_onnx=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':old_onnx['candidate_id']},
                           json={'name':'旧ONNX解释器候选不得新建','kind':'onnx','mode':'agent'})
    assert stale_onnx.status_code==409
    fresh_onnx=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':newer_onnx['candidate_id']},
                           json={'name':'新ONNX解释器候选','kind':'onnx','mode':'agent'})
    assert fresh_onnx.status_code==200
    discovered=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent'}).text
    assert '/isolated/rknn/' not in discovered and '/isolated/onnx/' not in discovered


def test_v39_create_agent_candidate_id_ignores_liveness_heartbeat_when_observation_content_is_unchanged(client,monkeypatch,tmp_path):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    repository,nodes,token,runtime=_real_agent_registry(tmp_path,monkeypatch,with_rknn=False,with_checked_at=False)
    old=_one_candidate(client,'onnx')
    assert old['selectable'] is True and 'checked_at' not in runtime
    first_hb=nodes.get_public('real-agent')['last_heartbeat_at']
    time.sleep(0.02)
    nodes.heartbeat('real-agent',token,{'reported_capabilities':['conversion'],'runtime':json.loads(json.dumps(runtime))})
    second_hb=nodes.get_public('real-agent')['last_heartbeat_at']
    assert second_hb!=first_hb
    new=_one_candidate(client,'onnx')
    assert new['state']=='available' and new['environment_id']==old['environment_id']
    assert new['candidate_id']==old['candidate_id']
    before=file.read_bytes()
    accepted=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':old['candidate_id']},
                         json={'name':'心跳刷新不改观察候选','kind':'onnx','mode':'agent'})
    assert accepted.status_code==200 and len(json.loads(file.read_text(encoding='utf-8')))==4


@pytest.mark.parametrize('chips',[
    ['rk3568','rk3576'],
    ['RK3568',' rk3576 '],
    [' RK3568 ',' RK3576 '],
    ['rk3576','rk3568'],
    ['rk3568',' RK3568 ','rk3576','RK3576 '],
    ['rk3568',23,'rk3576',None],
    ['rk3568','rk9999','RK3576'],
])
def test_agent_chip_names_are_canonical_unique_for_ambiguity_discovery_detection_and_post(client,monkeypatch,tmp_path,chips):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    repository,nodes,token,runtime=_real_agent_registry(tmp_path,monkeypatch,with_checked_at=True)
    stamp=runtime['checked_at']
    def report(names):
        return {'python_executable':'/isolated/onnx/py-a','environment_id':'env-a','checked_at':stamp,
                'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':stamp,
                    'supported_chips':names,'supported_precisions':['fp16','int8'],
                    'python_executable':'/isolated/rknn/py-a'}}
    nodes.heartbeat('real-agent',token,{'reported_capabilities':['conversion','conversion.rknn'],'runtime':report(['rk3568','rk3576'])})
    baseline=_one_candidate(client,'rockchip')
    assert baseline['state']=='not_checked' and baseline['selectable'] is False
    assert [cap['precisions'] for cap in baseline['chip_capabilities']]==[[],[]]
    nodes.heartbeat('real-agent',token,{'reported_capabilities':['conversion','conversion.rknn'],'runtime':report(chips)})
    candidate=_one_candidate(client,'rockchip')
    assert candidate['state']=='not_checked' and candidate['selectable'] is False
    assert candidate['candidate_id']==baseline['candidate_id'] and candidate['environment_id']==baseline['environment_id']
    assert candidate['chip_capabilities']==baseline['chip_capabilities']
    reverse=client.post('/api/v66/projects/p/conversion-environment/discover',
                        json={'mode':'agent','kind':'rockchip','chip':'rk3576','precision':'int8'}).json()
    assert reverse['matched']==0 and reverse['items']==[]
    checked=api._detect_agent_deploy_resource({'id':'canonical-chips','kind':'rockchip','mode':'agent','status':'unchecked'})
    assert checked['status']=='missing' and checked['supported_chips']==[]
    secrets,saves=_install_agent_write_counter(api,monkeypatch)
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    rejected=client.post('/api/v39/deploy/resources',headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},
                         json={'name':'多芯片模糊候选不得新建','kind':'rockchip','mode':'agent'})
    assert rejected.status_code==409 and file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]


def test_agent_discovery_and_detection_share_explicit_tool_and_chip_precision(tmp_path, monkeypatch, client):
    _setup_resources(tmp_path, monkeypatch)
    _, nodes, token, runtime = _real_agent_registry(tmp_path, monkeypatch, with_checked_at=True)
    rockchip = runtime["rknn_toolkit2"]
    rockchip.update(supported_chips=["rk3568", "rk3576"], supported_precisions=[" FP16 "],
                    chip_capabilities={" RK3568 ": {"precisions": ["FP16"]}, "rk3576": {"precisions": ["INT8"]}})
    nodes.heartbeat("real-agent", token, {"reported_capabilities": ["conversion", "conversion.rknn"], "runtime": runtime})
    candidate = _one_candidate(client, "rockchip")
    assert candidate["selectable"]
    assert {item["chip"]: item["precisions"] for item in candidate["chip_capabilities"]} == {
        "rk3568": ["fp16"], "rk3576": [],
    }
    detected = api._detect_agent_deploy_resource({"id": "isolated", "kind": "rockchip", "mode": "agent"})
    assert detected["status"] == "ready"
    assert detected["agent_nodes"][0]["chip_capabilities"] == {"rk3568": {"precisions": ["fp16"]}}
    assert _one_candidate(client, "onnx")["selectable"]


@pytest.mark.parametrize('bad_chips',[23,'rk3568',{'rk3568':{'precisions':['fp16']}},None,[23],[None,23],['rk3568',23]])
@pytest.mark.parametrize('bad_first',[False,True])
def test_malformed_agent_rknn_chip_report_is_isolated_by_node_and_toolchain(client,monkeypatch,tmp_path,bad_chips,bad_first):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    repository,nodes,token,runtime=_real_agent_registry(tmp_path,monkeypatch,with_checked_at=True)
    stamp=runtime['checked_at']
    allowed=['conversion','conversion.rknn']
    _,bad_token=nodes.create({'node_id':'bad-agent','display_name':'坏上报节点','allowed_capabilities':allowed})
    nodes.heartbeat('bad-agent',bad_token,{'reported_capabilities':allowed,'runtime':{
        'python_executable':'/isolated/bad/onnx','environment_id':'bad-env','checked_at':stamp,
        'rknn_toolkit2':{'available':True,'version':'2.3.2','checked_at':stamp,
            'supported_chips':bad_chips,'supported_precisions':['fp16','int8'],
            'python_executable':'/isolated/bad/rknn'}}})
    class OrderedNodes:
        def __init__(self,_repository):pass
        def list_public(self):
            rows=nodes.list_public()
            return list(reversed(rows)) if bad_first else rows
    monkeypatch.setattr(api,'ServiceNodeRepository',OrderedNodes)
    rockchip=client.post('/api/v66/projects/p/conversion-environment/discover',
                         json={'mode':'agent','kind':'rockchip'}).json()
    rknn_items=[item for item in rockchip['items'] if item['kind']=='rockchip']
    healthy=[item for item in rknn_items if item['node_id']=='real-agent']
    assert len(healthy)==1 and healthy[0]['state']=='available' and healthy[0]['selectable'] is True
    assert all(not item['selectable'] for item in rknn_items if item['node_id']=='bad-agent')
    assert any(f.get('node_id')=='bad-agent' and f.get('code')=='node_report_invalid' for f in rockchip['failures'])
    onnx=client.post('/api/v66/projects/p/conversion-environment/discover',
                     json={'mode':'agent','kind':'onnx'}).json()
    assert {item['node_id'] for item in onnx['items'] if item['kind']=='onnx'}=={'real-agent','bad-agent'}
    assert all(item['state']=='available' and item['selectable'] for item in onnx['items'] if item['kind']=='onnx')
    checked=api._detect_agent_deploy_resource({'id':'rknn-health','kind':'rockchip','mode':'agent','status':'unchecked'})
    assert checked['status']=='ready'
    assert [row['node_id'] for row in checked['agent_nodes']]==['real-agent']
    assert checked['supported_chips']==['rk3588'] and checked['supported_precisions']==['fp16']
    checked_onnx=api._detect_agent_deploy_resource({'id':'onnx-health','kind':'onnx','mode':'agent','status':'unchecked'})
    assert checked_onnx['status']=='ready'
    assert {row['node_id'] for row in checked_onnx['agent_nodes']}=={'real-agent','bad-agent'}


@pytest.mark.parametrize('mutation',['authorization','offline','expired','removed'])
def test_v39_create_agent_candidate_rechecks_mutated_authority_at_lock_entry(client,monkeypatch,tmp_path,mutation):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    from platform_core import conversion_management_service as management_service
    stamp=datetime.now(timezone.utc).isoformat()
    nodes=_post_agent_nodes(checked_at=stamp)
    class ServiceNodes:
        def __init__(self,_repository):pass
        def list_public(self):return json.loads(json.dumps(nodes))
    monkeypatch.setattr(management_service,'ServiceNodeRepository',ServiceNodes)
    monkeypatch.setattr(api,'ServiceNodeRepository',ServiceNodes)
    candidate=client.post('/api/v66/projects/p/conversion-environment/discover',
                          json={'mode':'agent','kind':'rockchip'}).json()['items'][0]
    assert candidate['selectable'] is True
    secrets,saves=_install_agent_write_counter(api,monkeypatch)
    original_lock=api._DEPLOY_RESOURCES_WRITE_LOCK
    class RevokeBeforeLock:
        entered=False
        def __enter__(self):
            if not self.entered:
                self.entered=True
                if mutation=='authorization':nodes[0]['effective_capabilities']=[]
                elif mutation=='offline':nodes[0]['online']=False
                elif mutation=='expired':nodes[0]['runtime']['rknn_toolkit2']['checked_at']='2000-01-01T00:00:00+00:00'
                else:nodes.clear()
            return original_lock.__enter__()
        def __exit__(self,*args):return original_lock.__exit__(*args)
    monkeypatch.setattr(api,'_DEPLOY_RESOURCES_WRITE_LOCK',RevokeBeforeLock())
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    rejected=client.post('/api/v39/deploy/resources',
                          headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},
                          json={'name':'锁入口失效不得写入','kind':'rockchip','mode':'agent'})
    assert rejected.status_code==409 and '证据已失效' in rejected.json()['detail']
    assert file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]


@pytest.mark.parametrize('expired',[False,True])
def test_v39_create_agent_candidate_finds_only_candidate_beyond_first_page(client,monkeypatch,tmp_path,expired):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    from platform_core import conversion_management_service as management_service
    stamp=datetime.now(timezone.utc).isoformat()
    nodes=_post_agent_nodes(201,checked_at=stamp)
    class ServiceNodes:
        def __init__(self,_repository):pass
        def list_public(self):return json.loads(json.dumps(nodes))
    monkeypatch.setattr(management_service,'ServiceNodeRepository',ServiceNodes)
    monkeypatch.setattr(api,'ServiceNodeRepository',ServiceNodes)
    page=client.post('/api/v66/projects/p/conversion-environment/discover',
                     json={'mode':'agent','kind':'rockchip','limit':1,'offset':200}).json()
    assert page['matched']==201 and len(page['items'])==1
    candidate=page['items'][0];assert candidate['selectable'] is True and candidate['node_id']=='post-node-200'
    if expired:nodes[200]['runtime']['rknn_toolkit2']['checked_at']='2000-01-01T00:00:00+00:00'
    before=file.read_bytes()
    response=client.post('/api/v39/deploy/resources',
                         headers={'X-Conversion-Discovery-Candidate':candidate['candidate_id']},
                         json={'name':'第201节点候选新建','kind':'rockchip','mode':'agent'})
    if expired:
        assert response.status_code==409 and file.read_bytes()==before
    else:
        assert response.status_code==200 and len(json.loads(file.read_text(encoding='utf-8')))==4


@pytest.mark.parametrize("version", [None, "", " \t", 23, "2.3.2"])
@pytest.mark.parametrize("explicit_matrix", [False, True])
def test_rknn_discovery_and_admission_require_observed_sdk_version(
    client, monkeypatch, tmp_path, version, explicit_matrix,
):
    from platform_core.compute_platform_catalog import resolve_chip_capability, resolve_conversion_contract

    file, *_ = _setup_resources(tmp_path, monkeypatch)
    resource = json.loads(file.read_text(encoding="utf-8"))[0]
    resource["version"] = version
    if explicit_matrix:
        resource["chip_capabilities"] = {"rk3588": {"precisions": ["fp16"]}}
    file.write_text(json.dumps([resource]), encoding="utf-8")
    result = client.post("/api/v66/projects/p/conversion-environment/discover", json={
        "mode": "local", "kind": "rockchip", "resource_id": resource["id"],
    })
    assert result.status_code == 200, result.text
    candidate, = result.json()["items"]
    catalog = {
        "vendors": [{"id": "r", "template_id": "rknn", "enabled": True}],
        "chips": [{"id": "rk3588", "vendor_id": "r", "sdk_code": "rk3588", "enabled": True}],
    }
    scope = {"vendor_id": "r", "chip_id": "rk3588", "resource": resource}
    capability = resolve_chip_capability(catalog, **scope)
    contract = resolve_conversion_contract(catalog, **scope, version={}, params={"precision": "fp16"})
    allowed = version == "2.3.2"
    assert candidate["selectable"] is capability["ready"] is contract["ready"] is allowed
    if not allowed:
        assert candidate["reason_code"] == "capability_evidence_incomplete"
        assert capability["status"] == contract["status"] == "pending_detection"
        assert capability["allowed_precisions"] == []


def test_discovery_filters_by_reported_sdk_version(client,monkeypatch,tmp_path):
    _setup_resources(tmp_path,monkeypatch)
    found=client.post('/api/v66/projects/p/conversion-environment/discover',
                      json={'mode':'agent','sdk_version':'2.3.2'})
    assert found.status_code==200
    assert found.json()['matched']>=1
    assert all(item['sdk_version']=='2.3.2' for item in found.json()['items'])
    missing=client.post('/api/v66/projects/p/conversion-environment/discover',
                        json={'mode':'agent','sdk_version':'9.9.9'})
    assert missing.status_code==200 and missing.json()['matched']==0
    first=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent','limit':1})
    first_body=first.json()
    assert first_body['matched']==4 and len(first_body['items'])==1
    assert first_body['page']=={'limit':1,'offset':0,'returned':1,'has_more':True}
    second=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent','limit':1,'offset':3})
    second_body=second.json()
    assert second_body['matched']==4 and len(second_body['items'])==1
    assert second_body['page']=={'limit':1,'offset':3,'returned':1,'has_more':False}
    assert first_body['items'][0]['candidate_id']!=second_body['items'][0]['candidate_id']
    notices=first_body['target_notices']
    assert any(n['template_id']=='huawei' and n['state']=='unavailable' and n['reason_code']=='not_adapted' for n in notices)
    assert not any(n['template_id']=='cambricon' for n in notices)
    assert not any(item['kind']=='cambricon' for item in first_body['items'])


def test_configured_python_allowlist_lists_distinct_environments_without_execution_or_paths(monkeypatch,tmp_path):
    interpreters=[]
    for name in ('env-a','env-b'):
        root=tmp_path/name;target=root/'bin'/'python.exe';target.parent.mkdir(parents=True);target.write_text('fixture only')
        (root/'pyvenv.cfg').write_text('home = isolated\nversion = 3.10.12\n',encoding='utf-8');interpreters.append(str(target))
    monkeypatch.setenv('MC_CONVERSION_PYTHON_EXECUTABLES',os.pathsep.join(interpreters+['relative/ignored']))
    row={'id':'isolated-local','kind':'python','mode':'local','status':'ready','targets':['onnx'],'supported_chips':[],
         'supported_precisions':[],'version':'','last_checked_at':''}
    file=tmp_path/'deploy_resources.json';file.write_text(json.dumps([row]),encoding='utf-8')
    result=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(mode='local',kind='python'),
                                            resources_file=file,node_rows=[])
    configured=[item for item in result['items'] if item['evidence_source']=='configured_python_metadata']
    assert len(configured)==2
    assert len({item['candidate_id'] for item in configured})==2
    assert len({item['environment_id'] for item in configured})==2
    assert all(item['state']=='not_checked' and item['selectable'] is False and item['sdk_version']=='' for item in configured)
    assert all(item['environment_id'].startswith('local_python_') for item in configured)
    assert all('3.10.12' in item['display_name'] for item in configured)
    dumped=json.dumps(result)
    assert 'fixture only' not in dumped and str(tmp_path) not in dumped


def test_configured_container_manifest_is_static_unverified_and_path_private(monkeypatch,tmp_path):
    manifest=tmp_path/'containers.json'
    manifest.write_text(json.dumps([
        {'id':'ctr-a','name':'隔离容器甲','image':'registry.internal/private-image-a:sha256-aaa','python_version':'3.10.12'},
        {'id':'ctr-b','name':'隔离容器乙','image':'registry.internal/private-image-b:sha256-bbb','python_version':'3.10.12'},
        {'id':'ctr-a','name':'重复身份应忽略','image':'other'},
        'not-an-object',
    ],ensure_ascii=False),encoding='utf-8')
    monkeypatch.setenv('MC_CONVERSION_CONTAINER_MANIFEST',str(manifest))
    result=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(source='local_runtime'),
                                            resources_file=tmp_path/'unused.json',node_rows=[])
    containers=[item for item in result['items'] if item['evidence_source']=='configured_container_manifest']
    assert [item['display_name'].split(' · ')[0] for item in containers]==['已配置容器 隔离容器甲','已配置容器 隔离容器乙']
    assert len({item['environment_id'] for item in containers})==2
    assert all(item['kind']=='container' and item['state']=='not_checked' and item['selectable'] is False for item in containers)
    assert all(item['targets']==[] and item['chip_capabilities']==[] and item['sdk_version']=='' for item in containers)
    assert result['scope']['configured_containers']=='read'
    dumped=json.dumps(result,ensure_ascii=False)
    assert 'private-image-a' not in dumped and str(tmp_path) not in dumped
    manifest.write_text('{broken',encoding='utf-8')
    unavailable=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(source='local_runtime'),
                                                  resources_file=tmp_path/'unused.json',node_rows=[])
    assert unavailable['scope']['configured_containers']=='unavailable'
    assert any(f['code']=='configured_container_manifest_unreadable' for f in unavailable['failures'])
    assert not any(item['evidence_source']=='configured_container_manifest' for item in unavailable['items'])


def test_discovery_single_source_retry_does_not_touch_other_sources(tmp_path,monkeypatch):
    file,_,_=_setup_resources(tmp_path,monkeypatch)
    metadata={'ok':True,'read_only':True,'server':'mc-deploy-server','environment':{
        'python_executable':'/remote/venv/python','python_version':'3.10.12','machine':'x86_64','packages':{}}}
    calls=[]
    def provider(row):calls.append(row['id']);return metadata
    resources=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(mode='remote',resource_id='remote-old',
        live_remote=True,source='resources'),resources_file=file,node_rows=[],remote_metadata_provider=provider)
    assert calls==[] and resources['matched']==1
    assert [item['evidence_source'] for item in resources['items']]==['registered_remote_response']
    remote=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(mode='remote',resource_id='remote-old',
        live_remote=True,source='remote_runtime'),resources_file=file,node_rows=[],remote_metadata_provider=provider)
    assert calls==['remote-old']
    assert [item['evidence_source'] for item in remote['items']]==['remote_runtime_metadata']
    local=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(source='local_runtime',live_remote=True),
        resources_file=file,node_rows=[],remote_metadata_provider=provider)
    assert calls==['remote-old']
    assert {item['mode'] for item in local['items']}=={'local'}
    assert all(item['evidence_source'] in {'host_runtime_metadata','configured_python_metadata'} for item in local['items'])
    raw=json.loads(file.read_text(encoding='utf-8'));file.write_text(json.dumps([*raw,'not-an-object']),encoding='utf-8')
    retry_remote=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(mode='remote',
        resource_id='remote-old',live_remote=True,source='remote_runtime'),resources_file=file,node_rows=[],
        remote_metadata_provider=provider)
    assert all(item['evidence_source']=='remote_runtime_metadata' for item in retry_remote['items'])
    assert not any(f['source']=='resources' for f in retry_remote['failures'])
    file.write_text('{broken snapshot',encoding='utf-8')
    local_without_snapshot=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(
        source='local_runtime'),resources_file=file,node_rows=[])
    assert any(item['evidence_source']=='host_runtime_metadata' for item in local_without_snapshot['items'])
    assert not any(f['source']=='resources' for f in local_without_snapshot['failures'])
    assert local_without_snapshot['scope']['resources_snapshot']=='not_requested'


def test_v66_discovery_applies_existing_project_authorization_before_read(client):
    denied=client.post('/api/v66/projects/bad.project/conversion-environment/discover',json={})
    assert denied.status_code==404
    assert '无权访问' in denied.json()['detail']


def test_discovery_rejects_unknown_retry_source_instead_of_silent_empty(client):
    response=client.post('/api/v66/projects/p/conversion-environment/discover',json={'source':'not-a-source'})
    assert response.status_code==422
    conflict=client.post('/api/v66/projects/p/conversion-environment/discover',
                         json={'source':'agent_registry','mode':'local'})
    assert conflict.status_code==422


def test_agent_mode_prefilters_resource_and_local_sources_before_reading(tmp_path):
    file=tmp_path/'broken-resources.json';file.write_text('{broken',encoding='utf-8')
    result=discover_conversion_environments('p',ConversionEnvironmentDiscoveryReq(mode='agent'),
                                            resources_file=file,node_rows=[])
    assert result['matched']==0 and result['items']==[]
    assert result['failures']==[]
    assert result['scope']['resources_snapshot']=='not_requested'
    assert result['scope']['local_runtime']=='not_requested'
    assert result['scope']['configured_python']=='not_requested'
    assert result['scope']['configured_containers']=='not_requested'
    assert result['scope']['agent_registry']=='read'


def test_agent_to_local_environment_change_invalidates_old_chip_matrix_and_candidate(client,monkeypatch,tmp_path):
    """Real isolated registry + FastAPI: a switched local resource must not inherit
    the Agent per-chip matrix, and the stale discovery candidate must fail closed."""
    from filelock import FileLock
    from tests.unit.test_service_nodes import registry
    from platform_core import conversion_management_service as management_service
    from platform_core.compute_platform_catalog import resolve_chip_capability
    file=tmp_path/'deploy_resources.json';file.write_text('[]',encoding='utf-8')
    monkeypatch.setattr(api,'DEPLOY_RESOURCES_FILE',file)
    monkeypatch.setattr(api,'_DEPLOY_RESOURCES_WRITE_LOCK',FileLock(str(file)+'.lock'))
    repository,nodes=registry(tmp_path)
    caps=['conversion','conversion.rknn']
    _,token=nodes.create({'node_id':'alpha','display_name':'test','connection_mode':'agent',
                          'allowed_capabilities':caps})
    stamp=datetime.now(timezone.utc).isoformat()
    rknn={'available':True,'version':'2.2.0','checked_at':stamp,
          'supported_chips':['rk3568','rk3576'],
          'chip_capabilities':{'rk3568':{'precisions':['int8']},'rk3576':{'precisions':['fp16']}}}
    nodes.heartbeat('alpha',token,{'reported_capabilities':caps,'runtime':{'rknn_toolkit2':rknn}})
    monkeypatch.setattr(api,'shared_task_repository',lambda:repository)
    monkeypatch.setattr(api,'ServiceNodeRepository',lambda _repository:nodes)
    monkeypatch.setattr(management_service,'ServiceNodeRepository',lambda _repository:nodes)
    monkeypatch.setattr(api,'_builtin_deploy_resources',lambda:[])
    catalog={'vendors':[{'id':'v','template_id':'rknn','enabled':True}],
             'chips':[{'id':c,'vendor_id':'v','name':c.upper(),'sdk_code':c,'enabled':True,'constraint_id':'rknn-verified'}
                      for c in ('rk3568','rk3576')]}
    base='/api/v39/deploy/resources'
    discover='/api/v66/projects/p/conversion-environment/discover'
    created=client.post(base,json={'name':'isolated-switch','kind':'rockchip','mode':'agent'})
    assert created.status_code==200,created.text
    rid=created.json()['id'];url=base+'/'+rid
    agent=client.post(url+'/detect')
    assert agent.status_code==200,agent.text
    agent_body=agent.json()
    assert agent_body['status']=='ready' and agent_body['chip_capabilities']=={
        'rk3568':{'precisions':['int8']},'rk3576':{'precisions':['fp16']}}
    good_agent=resolve_chip_capability(catalog,vendor_id='v',chip_id='rk3568',resource=agent_body)
    assert good_agent['status']=='convertible' and good_agent['allowed_precisions']==['int8']
    old_candidate=client.post(discover,json={'mode':'agent','kind':'rockchip'}).json()['items']
    old_candidate=next(item for item in old_candidate if item.get('node_id')=='alpha')
    assert old_candidate['selectable'] is True
    edit=client.put(url,headers={'If-Match':agent_body['config_revision']},
                    json={'name':'isolated-switch','kind':'rockchip','mode':'local','python_path':'/isolated/py'})
    assert edit.status_code==200,edit.text
    edited=edit.json()
    assert edited['mode']=='local' and edited['status']=='unchecked'
    # This is the exact stale-state anti-example: old Agent fields were still present.
    assert not edited.get('chip_capabilities')
    assert not edited.get('precision_capabilities')
    assert not edited.get('supported_precisions') and not edited.get('supported_chips')
    persisted=next(item for item in json.loads(file.read_text(encoding='utf-8')) if item['id']==rid)
    assert not persisted.get('chip_capabilities') and not persisted.get('version')
    assert not persisted.get('agent_nodes') and not persisted.get('last_checked_at')
    probe={'available':True,'version':'2.3.2','supported_chips':['rk3568','rk3576']}
    monkeypatch.setattr(api,'probe_rknn_toolkit',lambda *args,**kwargs:dict(probe))
    local=client.post(url+'/detect')
    assert local.status_code==200,local.text
    local_body=local.json()
    assert local_body['status']=='ready' and local_body['version']=='2.3.2'
    assert local_body['supported_chips']==['rk3568','rk3576']
    assert not local_body.get('chip_capabilities')
    switched=client.post(discover,json={'mode':'local','resource_id':rid,'kind':'rockchip'}).json()['items'][0]
    assert switched['state']=='not_checked' and switched['reason_code']=='capability_evidence_incomplete'
    assert switched['selectable'] is False
    assert all(cap['precisions']==[] for cap in switched['chip_capabilities'])
    contract=resolve_chip_capability(catalog,vendor_id='v',chip_id='rk3568',resource=local_body)
    assert contract['status']=='pending_detection' and contract['allowed_precisions']==[]
    # A brand-new local resource with the same tool evidence gets the same conclusion.
    fresh=client.post(base,json={'name':'isolated-local-new','kind':'rockchip','mode':'local','python_path':'/isolated/py'})
    assert fresh.status_code==200,fresh.text
    fresh_detect=client.post(base+'/'+fresh.json()['id']+'/detect')
    assert fresh_detect.status_code==200
    fresh_body=fresh_detect.json()
    assert fresh_body['status']=='ready' and not fresh_body.get('chip_capabilities')
    fresh_obs=next(item for item in client.post(discover,json={'mode':'local','kind':'rockchip'}).json()['items']
                   if item.get('resource_id')==fresh.json()['id'])
    assert (fresh_obs['state'],fresh_obs['reason_code'],fresh_obs['selectable'])==(
        switched['state'],switched['reason_code'],switched['selectable'])
    # A carried-over candidate header and an invalid combination are rejected before any write.
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    secrets,saves=_install_agent_write_counter(api,monkeypatch)
    payload={'name':'isolated-switch','kind':'rockchip','mode':'local','python_path':'/isolated/py','remark':'confirm'}
    stale_put=client.put(url,headers={'If-Match':local_body['config_revision'],
                                       'X-Conversion-Discovery-Candidate':switched['candidate_id']},json=payload)
    stale_post=client.post(base,headers={'X-Conversion-Discovery-Candidate':switched['candidate_id']},
                           json={'name':'isolated-stale-create','kind':'rockchip','mode':'local'})
    assert stale_put.status_code==409 and stale_post.status_code==409
    assert file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]
    # A metadata-only edit keeps the valid local observation and writes exactly once.
    accepted=client.put(url,headers={'If-Match':local_body['config_revision']},
                        json={**payload,'remark':'display-only after rejected candidates'})
    assert accepted.status_code==200,accepted.text
    assert accepted.json()['remark']=='display-only after rejected candidates'
    assert accepted.json()['status']=='ready' and accepted.json()['supported_chips']==['rk3568','rk3576']
    assert len(saves)==1 and secrets.set_calls==0
    stored=next(item for item in json.loads(file.read_text(encoding='utf-8')) if item['id']==rid)
    assert stored['remark']=='display-only after rejected candidates'
    assert stored['status']=='ready' and not stored.get('chip_capabilities')


def test_agent_report_time_boundaries_reject_future_and_keep_healthy_sibling(client,monkeypatch,tmp_path):
    from datetime import timedelta
    from filelock import FileLock
    from platform_core import conversion_management_service as management_service
    from platform_core.conversion_resource_detection import TTL_SECONDS
    fixed=datetime(2026,12,20,12,0,0,tzinfo=timezone.utc)
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls,tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
    monkeypatch.setattr(discovery_module,'datetime',FrozenDateTime)
    monkeypatch.setattr(api,'datetime',FrozenDateTime)
    monkeypatch.setattr(management_service,'datetime',FrozenDateTime)

    def node(node_id,checked_at,heartbeat=None):
        rknn={'available':True,'version':'2.3.2','supported_chips':['rk3588'],
              'chip_capabilities':{'rk3588':{'precisions':['fp16']}}}
        if checked_at is not None:rknn['checked_at']=checked_at
        return {'node_id':node_id,'display_name':node_id,'online':True,'connection_mode':'agent',
                'effective_capabilities':['conversion.rknn'],
                'last_heartbeat_at':heartbeat if heartbeat is not None else fixed.isoformat(),
                'runtime':{'rknn_toolkit2':rknn}}
    checked={
        'normal':(fixed-timedelta(days=2)).isoformat(),
        'legal_tz':(fixed-timedelta(days=2)).astimezone(timezone(timedelta(hours=8))).isoformat(),
        'ttl_before':(fixed-timedelta(seconds=TTL_SECONDS-1)).isoformat(),
        'ttl_at':(fixed-timedelta(seconds=TTL_SECONDS)).isoformat(),
        'ttl_after':(fixed-timedelta(seconds=TTL_SECONDS+1)).isoformat(),
        'expired':(fixed-timedelta(days=365)).isoformat(),
        'future':(fixed+timedelta(days=365)).isoformat(),
        'invalid':'not-a-time',
    }
    for label,stamp in checked.items():
        items,_=_agent_candidates([node(label,stamp)],fixed)
        rockchip=next(item for item in items if item['kind']=='rockchip')
        if label in {'normal','legal_tz','ttl_before'}:
            assert rockchip['state']=='available' and rockchip['selectable'] is True,label
        elif label in {'ttl_at','ttl_after','expired'}:
            assert rockchip['state']=='expired' and rockchip['selectable'] is False,label
        else:
            assert rockchip['state']=='not_checked' and rockchip['selectable'] is False,label
            assert rockchip['reason_code']=='agent_report_time_missing',label
    # Missing explicit field keeps the existing heartbeat fallback; an explicit
    # invalid value must never fall back to that heartbeat.
    missing,_=_agent_candidates([node('missing',None)],fixed)
    assert missing[0]['state']=='available' and missing[0]['selectable'] is True
    invalid,_=_agent_candidates([node('explicit-invalid','not-a-time',fixed.isoformat())],fixed)
    assert invalid[0]['state']=='not_checked' and invalid[0]['reason_code']=='agent_report_time_missing'
    # A future report beside a healthy sibling must leave only the healthy candidate usable.
    future_at=(fixed+timedelta(days=365)).isoformat()
    items,_=_agent_candidates([node('future',future_at),node('healthy',fixed.isoformat())],fixed)
    rockchip={item['node_id']:item for item in items if item['kind']=='rockchip'}
    assert rockchip['future']['state']=='not_checked' and rockchip['future']['selectable'] is False
    assert rockchip['healthy']['state']=='available' and rockchip['healthy']['selectable'] is True

    # Formal detection uses the same future validity rule and does not treat the
    # future node as an eligible Agent observation.
    file=tmp_path/'deploy_resources.json';file.write_text('[]',encoding='utf-8')
    monkeypatch.setattr(api,'DEPLOY_RESOURCES_FILE',file)
    monkeypatch.setattr(api,'_DEPLOY_RESOURCES_WRITE_LOCK',FileLock(str(file)+'.lock'))
    monkeypatch.setattr(api,'_builtin_deploy_resources',lambda:[])
    class FakeNodes:
        def __init__(self,_repository):pass
        def list_public(self):return [node('future',future_at),node('healthy',fixed.isoformat())]
    monkeypatch.setattr(api,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(management_service,'ServiceNodeRepository',FakeNodes)
    monkeypatch.setattr(api,'shared_task_repository',lambda:object())
    detected=api._detect_agent_deploy_resource({'id':'agent-future-proof','kind':'rockchip','mode':'agent','status':'unchecked'})
    assert detected['status']=='ready' and detected['supported_chips']==['rk3588']
    assert [item['node_id'] for item in detected['agent_nodes']]==['healthy']
    assert detected['agent_nodes'][0]['chip_capabilities']=={'rk3588':{'precisions':['fp16']}}
    observed=client.post('/api/v66/projects/p/conversion-environment/discover',json={'mode':'agent','kind':'rockchip'}).json()
    by_node={item['node_id']:item for item in observed['items'] if item['kind']=='rockchip'}
    assert by_node['future']['state']=='not_checked' and by_node['future']['selectable'] is False
    assert by_node['healthy']['state']=='available' and by_node['healthy']['selectable'] is True
    before=file.read_bytes();mtime=file.stat().st_mtime_ns
    secrets,saves=_install_agent_write_counter(api,monkeypatch)
    rejected=client.post('/api/v39/deploy/resources',
                         headers={'X-Conversion-Discovery-Candidate':by_node['future']['candidate_id']},
                         json={'name':'future-candidate-must-not-save','kind':'rockchip','mode':'agent'})
    assert rejected.status_code==409 and file.read_bytes()==before and file.stat().st_mtime_ns==mtime
    assert secrets.set_calls==0 and saves==[]
    good=client.post('/api/v39/deploy/resources',
                     headers={'X-Conversion-Discovery-Candidate':by_node['healthy']['candidate_id']},
                     json={'name':'healthy-candidate-saves-once','kind':'rockchip','mode':'agent'})
    assert good.status_code==200,good.text
    assert len(json.loads(file.read_text(encoding='utf-8')))==1 and len(saves)==1 and secrets.set_calls==0
