import json
from platform_core.task_runtime import TaskRepository,TaskRecord,TaskKind

def test_training_query_filters_before_cursor_pagination_without_other_projects(tmp_path):
    repo=TaskRepository(tmp_path/'tasks.sqlite3')
    for i in range(6):repo.create(TaskRecord.new(f'train-{i}','p',TaskKind.TRAINING,'payload.json','training:auto'))
    repo.create(TaskRecord.new('other','q',TaskKind.TRAINING,'payload.json','training:auto'))
    first=repo.list(project_id='p',kinds=(TaskKind.TRAINING,),task_query='train',limit=2)
    second=repo.list(project_id='p',kinds=(TaskKind.TRAINING,),task_query='train',limit=2,cursor=first.next_cursor)
    assert len(first.items)==len(second.items)==2 and first.next_cursor
    assert {t.task_id for t in first.items}.isdisjoint(t.task_id for t in second.items)
    assert not repo.list(project_id='p',task_query='other').items

def test_bounded_artifact_and_task_display_preserve_truth_and_hide_secrets(tmp_path):
    from dataclasses import replace
    from platform_core.training_reader_views import bounded_json,task_display
    from platform_core.task_runtime.artifacts import ArtifactStore
    store=ArtifactStore(tmp_path/'artifacts')
    store.atomic_write_json('t','payload.json',{'asset_algorithm_id':'a','version_id':'v','epochs':50,'token':'PRIVATE','dataset_selected_ids':['GT_SENTINEL']})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    task=replace(task,error='Authorization: Bearer SECRET_SENTINEL')
    result=task_display(task,store,detail=True)
    assert result['status']=='QUEUED' and result['algorithm_id']=='a' and result['configuration']['epochs']==50
    assert 'PRIVATE' not in json.dumps(result) and 'GT_SENTINEL' not in json.dumps(result)
    assert 'SECRET_SENTINEL' not in json.dumps(result)
    path=tmp_path/'large.json';path.write_text('x'*30)
    assert bounded_json(path,limit=10)[1]=='DEFERRED'


def test_training_reader_verifies_immutable_payload_and_keeps_display_budget(tmp_path):
    import hashlib
    from platform_core.task_runtime.payload_publications import _native_name
    from platform_core.training_reader_views import report_display, task_display
    from platform_core.task_runtime.artifacts import ArtifactStore

    store = ArtifactStore(tmp_path / 'artifacts')
    payload = json.dumps({'algorithm_asset_id': 'a', 'epochs': 50, 'workers': 4, 'large': 'x' * (40 * 1024)}).encode()
    ref = f'payload-versions/v1/{"0" * 64}/sha256-{hashlib.sha256(payload).hexdigest()}.json'
    from pathlib import Path
    path = Path(_native_name(store.root / 't' / ref))
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    task = TaskRecord.new('t', 'p', TaskKind.TRAINING, ref, 'training:auto')
    assert task_display(task, store)['metadata_state'] == 'DEFERRED'
    detail = task_display(task, store, detail=True)
    assert detail['algorithm_id'] == 'a' and detail['configuration']['epochs'] == 50
    store.atomic_write_json('t','result.json',{
        'training_report':{
            'history':[{'epoch':1,'map50':0},{'epoch':2,'map50_95':.4}],
            'actual_train_params':{'epochs':7,'workers':0},
        },
        'best_epoch':1,'completed_epochs':2,'completion_reason':'early_stopping',
        'actual_train_params':{'epochs':2,'batch':16,'token':'hidden'},
    })
    report=report_display('t',task,store,tmp_path/'absent.json',history_offset=1,history_limit=1)
    assert report['configuration']=={'epochs':50,'workers':4}
    assert report['actual_parameters']=={'epochs':2,'batch':16,'workers':0}
    assert report['result']['status']=='QUEUED' and report['result']['best_epoch']==1 and report['result']['completed_epochs']==2
    assert report['history']==[{'epoch':2,'map50_95':.4}] and report['history_total']==2
    assert report['test_metrics']['map50'] is None
    path.write_bytes(payload.replace(b'50', b'51'))
    assert task_display(task, store, detail=True)['metadata_state'] == 'ERROR'
    report=report_display('t',task,store,tmp_path/'absent.json')
    assert 'epochs' not in report['configuration'] and report['warnings']

    legacy=tmp_path/'legacy.json'
    legacy.write_text(json.dumps({'workers':0,'epochs':8,'requested_train_params':{'batch':12}}))
    historical=report_display('old',None,store,legacy)
    assert historical['configuration']=={'batch':12}
    assert historical['actual_parameters']=={}
    assert historical['historical_parameters']=={'workers':0,'epochs':8}

def test_report_display_warns_on_requested_actual_parameter_drift(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.training_reader_views import report_display

    store=ArtifactStore(tmp_path/'artifacts')
    payload={'epochs':10,'batch':4,'workers':4,'cache':False,'precision':'fp16',
             'imgsz':640,'device':'auto'}
    store.atomic_write_json('t','payload.json',payload)
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    actual={'epochs':10,'batch':16,'workers':4,'cache':False,'precision':'fp16',
            'imgsz':640,'device':'cuda:0'}
    store.atomic_write_json('t','result.json',{'training_report':{},
        'actual_train_params':actual})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['configuration']['batch']==4
    assert report['actual_parameters']['batch']==16
    drift=[value for value in report['warnings'] if 'batch=' in value]
    assert len(drift)==1
    assert 'batch=16' in drift[0] and '冻结/请求值 batch=4' in drift[0]
    # A resolved "auto" device is not an execution inconsistency.
    assert not [value for value in report['warnings'] if 'device=' in value]

    store.atomic_write_json('t','result.json',{'training_report':{},
        'actual_train_params':{**actual,'batch':4}})
    consistent=report_display('t',task,store,tmp_path/'missing.json')
    assert not [value for value in consistent['warnings'] if '冻结/请求值' in value]


def test_reader_history_falls_back_to_the_real_epoch_telemetry(tmp_path):
    """A durable training keeps its curve in the metrics owner, not the report."""
    import sqlite3
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.training_reader_views import report_display

    store=ArtifactStore(tmp_path/'artifacts')
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'training_report':{'metrics':{'metrics/mAP50(B)':0.0}}})
    metrics=store.artifact_path('t','training-metrics.sqlite3')
    db=sqlite3.connect(metrics)
    try:
        db.execute('CREATE TABLE summary(id INTEGER PRIMARY KEY, value TEXT)')
        db.execute("INSERT INTO summary VALUES(1,'{}')")
        db.execute('CREATE TABLE epochs(id INTEGER PRIMARY KEY, value TEXT)')
        db.execute('INSERT INTO epochs(value) VALUES(?)',(json.dumps({
            'epoch':1,'duration_seconds':2.5,'images_per_second':1.2,
            'metrics':{'metrics/mAP50(B)':0.125,'metrics/precision(B)':0.5},
            'losses':{'train/box_loss':1.5,'val/box_loss':1.25},
            'learning_rates':{'lr/pg0':0.01},
        }),))
        db.commit()
    finally:
        db.close()
    report=report_display('t',task,store,tmp_path/'missing.json')
    # The telemetry row is normalized into the flat report-history contract, so the
    # real measured curve and losses reach the page instead of epoch-only rows.
    assert report['history']==[{'epoch':1,'duration_seconds':2.5,'images_per_second':1.2,
        'map50':0.125,'precision':0.5,'box_loss':1.5,'val_box_loss':1.25,'learning_rate':0.01}]
    assert report['history_source']=='telemetry' and report['history_total']==1
    # A report that already owns its history keeps that authoritative source.
    store.atomic_write_json('t','result.json',{'training_report':{'history':[{'epoch':1,'map50':0.25}]}})
    own=report_display('t',task,store,tmp_path/'missing.json')
    assert own['history']==[{'epoch':1,'map50':0.25}] and own['history_source']=='report'
    # Neither report history nor telemetry stays an honest missing state.
    metrics.unlink()
    store.atomic_write_json('t','result.json',{'training_report':{}})
    missing=report_display('t',task,store,tmp_path/'missing.json')
    assert missing['history']==[] and missing['history_source']=='missing'
