def test_remote_health_exposes_rknn_sdk_capability_fields(monkeypatch,tmp_path):
    monkeypatch.setenv('MC_REMOTE_DEPLOY_DATA_DIR',str(tmp_path/'isolated-remote'))
    import remote_deploy_server as server

    tools={
        'targets':['rockchip'],'rknn_toolkit2':True,'rknn_version':'2.3.2',
        'rknn_supported_chips':['rk3588'],'supported_chips':['rk3588'],
        'supported_precisions':['fp16','int8'],
    }
    monkeypatch.setattr(server,'read_json',lambda path,default:{'api_key':'fixture-key','name':'隔离远程服务'})
    monkeypatch.setattr(server,'check_key',lambda key:None)
    monkeypatch.setattr(server,'detect_tools',lambda:tools)
    monkeypatch.setattr(server,'remote_config_revision',lambda:'fixture-revision')
    result=server.health(x_api_key='fixture-key')
    assert result['ok'] is True
    assert result['targets']==['rockchip']
    assert result['supported_chips']==['rk3588']
    assert result['supported_precisions']==['fp16','int8']
    assert result['tools']['rknn_version']=='2.3.2'
    assert result['version']!=result['tools']['rknn_version'], 'server software version stays distinct from SDK version'


def test_remote_discovery_is_lightweight_metadata_only_and_hides_config_secrets(monkeypatch):
    import json
    monkeypatch.setenv('MC_REMOTE_DEPLOY_DATA_DIR','unused-isolated-path')
    import remote_deploy_server as server
    monkeypatch.setattr(server,'read_json',lambda path,default:{'api_key':'private-discovery-key','python_path':'/configured/python'})
    monkeypatch.setattr(server,'check_key',lambda key:None)
    monkeypatch.setattr(server,'remote_config_revision',lambda:'rev-discovery')
    monkeypatch.setattr(server,'detect_tools',lambda: (_ for _ in ()).throw(AssertionError('discovery must not run heavy tools probe')))
    result=server.readonly_discovery(x_api_key='private-discovery-key')
    assert result['ok'] is True and result['read_only'] is True and result['scope']=='server_runtime'
    assert result['targets']==[] and result['chip_capabilities']==[]
    assert result['reason_code']=='explicit_detection_required'
    assert result['environment']['python_executable']
    assert result['environment']['configured_python']=='/configured/python'
    assert isinstance(result['environment']['packages'],dict)
    serialized=json.dumps(result,ensure_ascii=False)
    assert 'private-discovery-key' not in serialized and 'api_key' not in serialized
