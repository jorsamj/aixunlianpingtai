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


def _metrics_store(tmp_path, rows, summary=None):
    """Real telemetry sqlite in the existing reader shape (no mocked reader)."""
    import sqlite3
    from platform_core.task_runtime.artifacts import ArtifactStore
    store=ArtifactStore(tmp_path/'artifacts')
    path=store.artifact_path('t','training-metrics.sqlite3')
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS summary (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS epochs (id INTEGER PRIMARY KEY, value TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO summary VALUES (1,?)',(json.dumps(summary or {}),))
        for row in rows:
            db.execute('INSERT INTO epochs(value) VALUES (?)',(json.dumps(row),))
        db.commit()
    finally:
        db.close()
    return store, path


def test_report_separates_best_and_final_epochs_from_recorded_rows(tmp_path):
    """best is the recorded best epoch, never the last row."""
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[
        {'epoch':1,'attempt':2,'metrics':{'metrics/mAP50(B)':0.1}},
        {'epoch':2,'attempt':2,'metrics':{'metrics/mAP50(B)':0.5}},
        {'epoch':3,'attempt':2,'metrics':{'metrics/mAP50(B)':0.4}},
    ],{'attempt':2})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'best_epoch':2,'completed_epochs':3,
        'training_report':{'metrics':{'metrics/mAP50(B)':0.4}}})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['history_source']=='telemetry'
    assert [row['epoch'] for row in report['history']]==[1,2,3]
    assert report['metric_source']=='history'
    assert report['best_metrics']['map50']==0.5
    assert report['final_metrics']['map50']==0.4
    assert report['result']['best_epoch']==2 and report['result']['final_epoch']==3
    assert report['best_metrics']!=report['final_metrics']


def test_report_never_infers_best_from_the_last_row(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[
        {'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.1}},
        {'epoch':2,'attempt':1,'metrics':{'metrics/mAP50(B)':0.9}},
    ],{'attempt':1})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'completed_epochs':2,'training_report':{}})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['best_metrics']=={}
    assert report['metric_source']=='missing'
    assert report['final_metrics']['map50']==0.9 and report['result']['final_epoch']==2


def test_report_keeps_a_real_zero_metric_distinct_from_missing(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[{'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.0}}],{'attempt':1})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'best_epoch':1,'completed_epochs':1})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['best_metrics']['map50']==0
    assert report['final_metrics']['map50']==0
    assert report['best_metrics']['precision'] is None


def test_telemetry_history_excludes_a_previous_execution_attempt(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_metrics import read_metrics
    from platform_core.training_reader_views import report_display

    store,path=_metrics_store(tmp_path,[
        {'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.9}},
        {'epoch':2,'attempt':1,'metrics':{'metrics/mAP50(B)':0.95}},
        {'epoch':1,'attempt':2,'metrics':{'metrics/mAP50(B)':0.2}},
    ],{'attempt':2})
    telemetry=read_metrics(path,include_history=True)
    assert [row['epoch'] for row in telemetry['epochs']]==[1]
    assert telemetry['epoch_attempt']==2
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'best_epoch':1,'completed_epochs':1})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['history_total']==1 and report['history'][0]['map50']==0.2


def test_report_history_dedupes_duplicate_epochs_keeping_the_last_value(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[
        {'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.1}},
        {'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.3}},
        {'epoch':2,'attempt':1,'metrics':{'metrics/mAP50(B)':0.4}},
    ],{'attempt':1})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'completed_epochs':2})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['history_total']==2
    assert [row['map50'] for row in report['history']]==[0.3,0.4]


def test_report_history_pagination_boundaries_are_explicit(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[
        {'epoch':index,'attempt':1,'metrics':{'metrics/mAP50(B)':index/10}} for index in range(1,6)
    ],{'attempt':1})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'completed_epochs':5})
    page=report_display('t',task,store,tmp_path/'missing.json',history_offset=1,history_limit=2)
    assert page['history_total']==5 and page['history_offset']==1 and page['history_limit']==2
    assert [row['epoch'] for row in page['history']]==[2,3]
    assert page['history_truncated'] is True and page['history_has_next'] is True
    tail=report_display('t',task,store,tmp_path/'missing.json',history_offset=4,history_limit=2)
    assert [row['epoch'] for row in tail['history']]==[5]
    assert tail['history_has_next'] is False
    default=report_display('t',task,store,tmp_path/'missing.json')
    assert default['history_offset']==0 and len(default['history'])==5


def test_report_exposes_recorded_evaluation_summary_without_inventing_samples(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[{'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.3}}],{'attempt':1})
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{
        'completed_epochs':1,
        'evaluation':{'status':'succeeded','image_count':1,'ground_truth_box_count':2,
            'prediction_box_count':0,'error_sample_count':0,'error_samples':[]},
        'training_report':{'metrics':{'metrics/mAP50(B)':0.3}}})
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['evaluation_summary']=={'status':'succeeded','image_count':1,
        'ground_truth_box_count':2,'prediction_box_count':0,'error_sample_count':0}
    # A recorded zero stays a zero; it is never reported as missing.
    assert report['evaluation_summary']['prediction_box_count']==0
    assert report['evaluation_summary']['error_sample_count']==0
    # Without a recorded evaluation the summary stays empty instead of fabricated.
    store.atomic_write_json('t','result.json',{'completed_epochs':1,'training_report':{'metrics':{}}})
    empty=report_display('t',task,store,tmp_path/'missing.json')
    assert empty['evaluation_summary']=={}


def test_report_keeps_an_honest_missing_state_when_telemetry_is_unreadable(tmp_path):
    from platform_core.task_runtime import TaskRecord,TaskKind
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.training_metrics import read_metrics
    from platform_core.training_reader_views import report_display

    store=ArtifactStore(tmp_path/'artifacts')
    path=store.artifact_path('t','training-metrics.sqlite3')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b'not-a-sqlite-database')
    assert read_metrics(path,include_history=True)=={}
    task=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'completed_epochs':3,'training_report':{'metrics':{'metrics/mAP50(B)':0.4}}})
    report=report_display('t',task,store,tmp_path/'missing.json')
    # Verified report data stays readable; only the curve is honestly missing.
    assert report['state'] in {'AVAILABLE','PARTIAL'}
    assert report['history']==[] and report['history_total']==0
    assert report['history_source']=='missing' and report['metric_source']=='missing'
    assert report['val_metrics']['map50']==0.4
    assert report['result']['completed_epochs']==3


def test_terminal_task_uses_its_last_recorded_epoch_as_the_final_epoch(tmp_path):
    """A durable worker records current_epoch; the report names it the final epoch."""
    from dataclasses import replace
    from platform_core.task_runtime import TaskRecord,TaskKind,TaskStatus
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[
        {'epoch':1,'attempt':1,'metrics':{'metrics/mAP50(B)':0.2}},
        {'epoch':2,'attempt':1,'metrics':{'metrics/mAP50(B)':0.3}},
    ],{'attempt':1})
    queued=TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto')
    store.atomic_write_json('t','result.json',{'current_epoch':2,'best_epoch':2,
        'training_report':{'metrics':{'metrics/mAP50(B)':0.3}}})
    pending=report_display('t',queued,store,tmp_path/'missing.json')
    # A queued task must not claim a final epoch from a partial counter.
    assert pending['result']['final_epoch'] is None
    assert pending['final_metrics']=={}
    finished=replace(queued,status=TaskStatus.SUCCEEDED)
    done=report_display('t',finished,store,tmp_path/'missing.json')
    assert done['result']['final_epoch']==2
    assert done['final_metrics']['map50']==0.3
    assert done['best_metrics']['map50']==0.3 and done['metric_source']=='history'


def test_durable_report_matches_the_hosted_chain_contract(tmp_path):
    """Mirror the real durable task: worker job.json + handler result.json + telemetry."""
    from dataclasses import replace
    from platform_core.task_runtime import TaskRecord,TaskKind,TaskStatus
    from platform_core.training_reader_views import report_display

    store,_=_metrics_store(tmp_path,[
        {'epoch':1,'attempt':1,'duration_seconds':2.5,'images_per_second':1.2,
         'metrics':{'metrics/mAP50(B)':0.125,'metrics/precision(B)':0.5},
         'losses':{'train/box_loss':1.5,'val/box_loss':1.25}},
    ],{'attempt':1,'best_epoch':1})
    legacy=tmp_path/'job.json'
    legacy.write_text(json.dumps({'id':'t','task_id':'t','status':'SUCCEEDED','current_epoch':1,
        'total_epochs':1,'actual_train_params':{'epochs':1,'imgsz':96,'batch':1,'workers':0,'device':'cpu'}}),encoding='utf-8')
    store.atomic_write_json('t','result.json',{
        'task_id':'t','snapshot_id':'a'*64,
        'training_report':{'metrics':{'metrics/mAP50(B)':0.125,'metrics/precision(B)':0.5}},
        'evaluation':{'status':'succeeded','image_count':1,'ground_truth_box_count':1,
            'prediction_box_count':1,'error_sample_count':0,'error_samples':[],
            'benchmark_scope':{'schema_version':1,'test_image_count':1,'binding_level':'bundle_verified'}},
        'training_lineage':{'task_id':'t','algorithm_id':'a','version_id':'v'}})
    task=replace(TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto'),
                 status=TaskStatus.SUCCEEDED)
    report=report_display('t',task,store,legacy)
    # Exactly what the hosted chain asserts on the formal report response.
    assert report['history_source']=='telemetry'
    assert [row['epoch'] for row in report['history']]==[1]
    assert report['metric_source']=='history'
    assert report['result']['best_epoch']==1
    assert report['result']['final_epoch']==1
    assert report['best_metrics']['map50']==0.125
    assert report['final_metrics']['map50']==0.125
    assert report['evaluation_summary']['status']=='succeeded'
    assert report['evaluation_summary']['image_count']==1
    assert report['actual_parameters']['epochs']==1


def test_the_reader_consumes_the_best_epoch_the_recorder_actually_wrote(tmp_path):
    """End to end: real Ultralytics EarlyStopping -> recorder SQLite -> formal report."""
    from dataclasses import replace
    from ultralytics.utils.torch_utils import EarlyStopping
    from platform_core.task_runtime import TaskRecord,TaskKind,TaskStatus
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.training_metrics import TrainingMetrics
    from platform_core.training_reader_views import report_display

    class _Dataset:
        def __len__(self): return 4
    class _Loader:
        def __init__(self): self.dataset=_Dataset(); self.batch_size=1
    class _Trainer:
        def __init__(self, epoch, stopper):
            self.epoch=epoch; self.epochs=1; self.train_loader=_Loader()
            self.metrics={'metrics/mAP50(B)':0.37}; self.stopper=stopper

    store=ArtifactStore(tmp_path/'artifacts')
    path=store.artifact_path('t','training-metrics.sqlite3')
    stopper=EarlyStopping(patience=0)
    stopper(1,0.37)
    recorder=TrainingMetrics(path,{'resolved_batch':1},attempt=1)
    recorder.on_epoch_end(_Trainer(0,stopper))
    store.atomic_write_json('t','result.json',{'current_epoch':1,'training_report':{'metrics':{}}})
    task=replace(TaskRecord.new('t','p',TaskKind.TRAINING,'payload.json','training:auto'),
                 status=TaskStatus.SUCCEEDED)
    report=report_display('t',task,store,tmp_path/'missing.json')
    assert report['metric_source']=='history',report['metric_source']
    assert report['result']['best_epoch']==1
    assert report['result']['final_epoch']==1
    assert report['best_metrics']['map50']==0.37
    assert report['final_metrics']['map50']==0.37
    assert report['history_source']=='telemetry'
