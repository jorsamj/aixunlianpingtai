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
