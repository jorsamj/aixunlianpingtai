"""Bounded presentation of existing Task artifacts; no task execution or GT reads."""
import json
import re
from functools import lru_cache
from pathlib import Path
from .model_asset_views import fields,text,METRICS,PARAMETERS
from .task_runtime.public import task_to_public
from .task_runtime.payload_publications import VERSION_REF, PayloadPublicationError

CONFIG=PARAMETERS+('framework','model','requested_device','gpu_policy','precision','target','training_target','resource_id','node_id')
# Verifiable execution parameters only. Resolution-derived fields (for example a
# requested "auto" device) are skipped rather than reported as inconsistencies.
_COMPARABLE_PARAMS=('device','batch','workers','cache','precision','imgsz','epochs')
# The epoch telemetry owner stores Ultralytics keys (``metrics/mAP50(B)``,
# ``train/box_loss``). The report history contract is flat, so the reader view
# normalizes one recorded row instead of teaching the UI two shapes.
_HISTORY_METRICS=(
    ('map50',('map50','metrics/mAP50(B)','metrics/map50(B)')),
    ('map50_95',('map50_95','map5095','metrics/mAP50-95(B)','metrics/map50-95(B)')),
    ('precision',('precision','metrics/precision(B)','metrics/precision(b)')),
    ('recall',('recall','metrics/recall(B)','metrics/recall(b)')),
)


def _flat_history_row(row):
    """One recorded epoch row in the flat report-history shape (never invented)."""
    from collections.abc import Mapping
    if not isinstance(row, Mapping):
        return {}
    nested=row.get('metrics') if isinstance(row.get('metrics'),Mapping) else {}
    losses=row.get('losses') if isinstance(row.get('losses'),Mapping) else {}
    flat={key:value for key,value in row.items() if key not in {'metrics','losses','learning_rates','sampled_at'}}
    for target,aliases in _HISTORY_METRICS:
        for alias in aliases:
            if alias in nested: flat[target]=nested[alias]; break
            if alias in row: flat[target]=row[alias]; break
    for key,value in losses.items():
        name=str(key)
        flat[name.split('/',1)[1] if name.startswith('train/') else
             'val_'+name.split('/',1)[1] if name.startswith('val/') else name]=value
    learning_rates=row.get('learning_rates')
    if isinstance(learning_rates,Mapping) and learning_rates:
        flat.setdefault('learning_rate',next(iter(learning_rates.values())))
    return flat


def _comparable_param(value):
    if value is None or isinstance(value,bool):return value
    if isinstance(value,(int,float)):return float(value)
    if isinstance(value,(list,tuple)):return tuple(_comparable_param(item) for item in value)
    text=str(value).strip().lower()
    return text or None


def _parameter_consistency_warnings(requested,actual):
    """Warn (never block) when recorded execution differs from the frozen request."""
    warnings=[]
    for key in _COMPARABLE_PARAMS:
        if key not in requested or key not in actual:continue
        frozen_value=_comparable_param(requested[key])
        actual_value=_comparable_param(actual[key])
        if frozen_value is None or actual_value is None:continue
        if key=='device' and (frozen_value in ('auto','') or actual_value in ('auto','')):continue
        if frozen_value==actual_value:continue
        warnings.append(f"训练实际参数 {key}={actual[key]} 与冻结/请求值 {key}={requested[key]} 不一致（仅提示，不阻断提交）")
    return warnings

def attach_version_refs(rows,refs):
    for row in rows:
        match=refs.get(row['task_id'])
        if not match:continue
        conflict=match['reference_count']!=1 or bool(row.get('algorithm_id') and row['algorithm_id']!=match['algorithm_id']) or bool(row.get('version_id') and row['version_id']!=match['version_id'])
        row['identity_conflict']=row.get('identity_conflict',False) or conflict
        if not conflict:row.update({key:match[key] for key in ('algorithm_id','algorithm_name','version_id')})
    return rows

def bounded_json(path,limit=2*1024*1024):
    try:
        with Path(path).open('rb') as stream:
            raw=stream.read(limit+1)
        if len(raw)>limit:return {},'DEFERRED'
        value=json.loads(raw)
        return (value,'AVAILABLE') if isinstance(value,dict) else ({},'ERROR')
    except FileNotFoundError:return {},'MISSING'
    except (OSError,ValueError,UnicodeError):return {},'ERROR'

def _read_task_payload(task, artifacts, limit):
    try:
        if VERSION_REF.fullmatch(task.payload_ref):
            payload = artifacts.payload_reader.read_payload_version(task.task_id, task.payload_ref, max_bytes=limit).data
            payload, state = (payload, 'AVAILABLE') if isinstance(payload, dict) else ({}, 'ERROR')
        else:
            payload, state = bounded_json(artifacts.artifact_path(task.task_id, task.payload_ref), limit=limit)
    except PayloadPublicationError as error:
        payload, state = {}, {'PAYLOAD_SIZE_LIMIT': 'DEFERRED', 'PAYLOAD_VERSION_MISSING': 'MISSING'}.get(error.code, 'ERROR')
    except ValueError:
        payload, state = {}, 'ERROR'
    return payload, state

def _task_identity(payload,state):
    identity=payload.get('algorithm_identity') or {}
    identity=identity if isinstance(identity,dict) else {}
    ids={str(value) for value in (payload.get('asset_algorithm_id'),payload.get('algorithm_asset_id'),identity.get('id')) if value}
    return dict(metadata_state=state,algorithm_id=text(next(iter(ids))) if len(ids)==1 else None,
                algorithm_name=text(payload.get('asset_algorithm_name') or identity.get('name')),
                version_id=text(payload.get('auto_version_id') or payload.get('version_id')),identity_conflict=len(ids)>1)


def _task_display_fields(task):
    raw=task_to_public(task)  # Original status owner; deliberately no queue/worker scan.
    result=fields(raw,('task_id','project_id','kind','status','persisted_status','phase','progress_percent','created_at','updated_at','finished_at','worker_id','resource_key','resource_wait_reason','error','attempt'))
    result['queue_priority']=task.priority
    result['report_job_id']=task.task_id if task.kind.value=='TRAINING' else None
    return result


@lru_cache(maxsize=4096)
def _legacy_wall_identity(path, signature):
    # Only this compact display metadata is memoized. Details always use the
    # original artifact and digest-bound versions are always independently verified.
    return _task_identity(*bounded_json(path,32 * 1024))


def task_wall_display(task,artifacts):
    result=_task_display_fields(task)
    if VERSION_REF.fullmatch(task.payload_ref):
        return {**result,**_task_identity(*_read_task_payload(task,artifacts,32 * 1024))}
    try:
        # Most historic queue rows either have a simple request filename or
        # no local payload. Avoid resolving every ancestor for a missing file.
        if re.fullmatch(r'[A-Za-z0-9_-]+',task.task_id) and re.fullmatch(r'[A-Za-z0-9_-]+\.json',task.payload_ref):
            candidate=artifacts.root/task.task_id/task.payload_ref
            stat=candidate.stat()
            path=artifacts.artifact_path(task.task_id,task.payload_ref)
        else:
            path=artifacts.artifact_path(task.task_id,task.payload_ref)
            stat=path.stat()
        metadata=_legacy_wall_identity(path,(stat.st_mtime_ns,stat.st_ctime_ns,stat.st_size,stat.st_ino))
    except FileNotFoundError:
        metadata=_task_identity({},'MISSING')
    except (OSError,ValueError):
        metadata=_task_identity({},'ERROR')
    return {**result,**metadata}


def task_display(task,artifacts,detail=False):
    result=_task_display_fields(task)
    limit = 512 * 1024 if detail else 32 * 1024
    payload, state = _read_task_payload(task, artifacts, limit)
    result.update(_task_identity(payload,state))
    if detail:
        if task.kind.value == 'TRAINING_PREPARE':
            parent_id = str(payload.get('training_task_id') or '')
            if parent_id and task.task_id == f'trainprep_{parent_id}':
                result['related_task_id'] = parent_id
        result['configuration']=fields(payload,CONFIG)
        result['requested_execution']=fields(payload.get('execution'),CONFIG)
        finalized,final_state=bounded_json(artifacts.artifact_path(task.task_id,'result.json'))
        result['result_state']=final_state
        result['execution']=fields(finalized.get('execution'),('node_id','worker_id','device','gpu_name','started_at','finished_at','hostname','status'))
        result['started_at']=text(finalized.get('started_at') or (finalized.get('execution') or {}).get('started_at'))
    return result

def metrics(value):
    import math
    value=value if isinstance(value,dict) else {}
    aliases={'precision':('precision','metrics/precision(B)'),'recall':('recall','metrics/recall(B)'),
             'map50':('map50','mAP50','metrics/mAP50(B)'), 'map50_95':('map50_95','mAP50_95','metrics/mAP50-95(B)')}
    return {key:next((value[name] for name in names if type(value.get(name)) in (int,float) and math.isfinite(value[name])),None) for key,names in aliases.items()}

def _split_sample_evidence(snapshot, snapshot_id):
    from .snapshots import snapshot_content_matches_identity

    if not snapshot_content_matches_identity(snapshot, snapshot_id):
        return {}
    counts = {role: {"positive": 0, "confirmed_negative": 0} for role in ('train', 'validation', 'test')}
    for row in snapshot.get('images', []):
        role = row.get('role')
        if role not in counts:
            return {}
        state, box_count = row.get('annotation_state'), row.get('box_count')
        if state == 'confirmed_empty' and box_count == 0:
            counts[role]["confirmed_negative"] += 1
        elif state == 'annotated' and type(box_count) is int and box_count > 0:
            counts[role]["positive"] += 1
        else:
            return {}
    totals = snapshot.get('counts') or {}
    return counts if all(sum(values.values()) == totals.get(role) for role, values in counts.items()) else {}


def _dedupe_history(rows):
    """One row per recorded epoch; the last recorded value wins, order preserved."""
    seen = set()
    kept = []
    for row in reversed(rows):
        if not isinstance(row, dict):
            continue
        epoch = row.get('epoch')
        if type(epoch) is int:
            if epoch in seen:
                continue
            seen.add(epoch)
        kept.append(row)
    kept.reverse()
    return kept


def _checkpoint_binding_view(value):
    """One archived weight's checkpoint binding, without internal file paths."""
    value = value if isinstance(value, dict) else {}
    return fields(value, ('identity', 'role', 'file_name', 'size_bytes', 'phase',
                          'checkpoint_epoch', 'checkpoint_fitness', 'recorded_at',
                          'archived_run', 'evidence', 'derived_from_epoch',
                          'rewritten_by_final_eval', 'rewritten_after_save'))


def _checkpoint_rows_view(rows):
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        result.append(fields(row, ('epoch', 'local_epoch', 'phase', 'attempt', 'fitness',
                                   'size_bytes', 'mtime_ns', 'recorded_at',
                                   'accepted_as_best')))
    return result


def _final_validation_rows_view(rows):
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        view = fields(row, ('phase', 'attempt', 'at'))
        metrics_row = row.get('metrics') if isinstance(row.get('metrics'), dict) else {}
        view['metrics'] = metrics(metrics_row)
        checkpoint = row.get('checkpoint') if isinstance(row.get('checkpoint'), dict) else {}
        view['checkpoint'] = fields(checkpoint, ('size_bytes', 'mtime_ns', 'fitness', 'phase',
                                                 'attempt', 'checkpoint_epoch',
                                                 'checkpoint_fitness', 'derived_from_epoch',
                                                 'rewritten_by_final_eval'))
        result.append(view)
    return result


def report_display(job_id,task,artifacts,legacy_path,algorithm_id='',version_id='',history_offset=None,history_limit=200):
    from .reports import build_version_report,diagnose_training_history
    legacy,legacy_state=bounded_json(legacy_path)
    finalized,final_state=bounded_json(artifacts.artifact_path(job_id,'result.json')) if task else ({},'MISSING')
    if final_state in ('ERROR','DEFERRED'):return {'state':final_state,'message':'正式结果读取异常或超出摘要读取边界，请使用原报告入口'}
    if final_state=='MISSING' and legacy_state in ('ERROR','DEFERRED'):return {'state':legacy_state,'message':'历史报告记录读取异常或超出摘要读取边界'}
    if not task and legacy_state=='MISSING':return {'state':'NOT_FOUND','message':'没有此任务或报告记录'}
    for record in (legacy,finalized):
        trace=record.get('training_lineage') or {}
        if any(str(value)!=job_id for value in (record.get('id'),record.get('task_id'),trace.get('task_id')) if value):return {'state':'IDENTITY_CONFLICT','message':'任务报告身份冲突'}
        if algorithm_id and any(str(value)!=algorithm_id for value in (record.get('asset_algorithm_id'),record.get('algorithm_asset_id'),trace.get('algorithm_id')) if value):return {'state':'IDENTITY_CONFLICT','message':'算法报告身份冲突'}
        if version_id and any(str(value)!=version_id for value in (record.get('auto_version_id'),record.get('version_id'),trace.get('version_id')) if value):return {'state':'IDENTITY_CONFLICT','message':'版本报告身份冲突'}
    committed=finalized.get('training_report')
    committed=committed if isinstance(committed,dict) and committed else None
    report=committed or (legacy.get('training_report') if isinstance(legacy.get('training_report'),dict) else {})
    evaluation=finalized.get('evaluation') if isinstance(finalized.get('evaluation'),dict) else legacy.get('evaluation') or report.get('test_result') or {}
    canonical=build_version_report({**legacy,'training_report':report,'evaluation':evaluation,
        'metric_credibility':finalized.get('metric_credibility') if task else None})
    original_history=report.get('history') or []
    original_history=original_history if isinstance(original_history,list) else []
    history_source='report' if original_history else 'missing'
    telemetry_summary={}
    if not original_history and task is not None:
        # Durable trainings keep their epoch telemetry in the task metrics
        # database, not inside training_report. Reuse the same read-only owner
        # the legacy report already reads, so the reader view shows the real
        # curve instead of an empty one; still never invents a row.
        from .training_metrics import read_metrics
        try:
            telemetry=read_metrics(artifacts.artifact_path(job_id,'training-metrics.sqlite3'),include_history=True)
        except (OSError,ValueError):
            telemetry={}
        epochs=telemetry.get('epochs') if isinstance(telemetry,dict) else None
        if isinstance(epochs,list):
            original_history=[_flat_history_row(row) for row in epochs if isinstance(row,dict)]
            history_source='telemetry' if original_history else 'missing'
        telemetry_summary=dict(telemetry) if isinstance(telemetry,dict) else {}
    original_history=_dedupe_history(original_history)
    history_total=len(original_history)
    history_start=max(0,history_total-200) if history_offset is None else history_offset
    history=[fields(row,('epoch','map50','map50_95','mAP50_95','map5095','precision','recall','f1','F1','box_loss','val_box_loss','cls_loss','val_cls_loss','dfl_loss','val_dfl_loss','learning_rate','duration_seconds','images_per_second')) for row in original_history[history_start:history_start+history_limit] if isinstance(row,dict)]
    quality=diagnose_training_history([fields(row,('epoch','map50','precision','recall','box_loss','val_box_loss','cls_loss','val_cls_loss','dfl_loss','val_dfl_loss')) for row in original_history[-200:] if isinstance(row,dict)])
    warnings=[text(row.get('phenomenon'))+'；'+text(row.get('action')) for row in quality['findings']]
    gates=report.get('gate_events') or legacy.get('gate_events') or []
    warnings.extend(text(row if isinstance(row,str) else row.get('message') or row.get('reason') or row.get('code')) for row in gates[:20] if isinstance(row,(str,dict)))
    has_metrics=any(value is not None for value in metrics(canonical['metrics']).values())
    state='AVAILABLE' if report else 'PARTIAL' if has_metrics else 'NOT_GENERATED'
    payload={}
    if task:
        payload, payload_state = _read_task_payload(task, artifacts, 512 * 1024)
        if payload_state in ('ERROR','DEFERRED'):
            warnings.append('任务配置无法核验或超出读取边界，其他已记录结果仍可查看。')
    configuration={
        **fields(payload,CONFIG),
        **fields(report.get('requested_train_params'),CONFIG),
        **fields(legacy.get('requested_train_params'),CONFIG),
        **fields(finalized.get('requested_train_params'),CONFIG),
    }
    actual={
        **fields(legacy.get('actual_train_params'),CONFIG),
        **fields(report.get('actual_train_params'),CONFIG),
        **fields(finalized.get('actual_train_params'),CONFIG),
    }
    requested_comparable={
        **fields(payload,_COMPARABLE_PARAMS),
        **fields(report.get('requested_train_params'),_COMPARABLE_PARAMS),
        **fields(legacy.get('requested_train_params'),_COMPARABLE_PARAMS),
        **fields(finalized.get('requested_train_params'),_COMPARABLE_PARAMS),
    }
    actual_comparable={
        **fields(legacy.get('actual_train_params'),_COMPARABLE_PARAMS),
        **fields(report.get('actual_train_params'),_COMPARABLE_PARAMS),
        **fields(finalized.get('actual_train_params'),_COMPARABLE_PARAMS),
    }
    warnings.extend(_parameter_consistency_warnings(requested_comparable,actual_comparable))
    historical={key:value for key,value in fields(legacy,CONFIG).items()
                if key not in configuration and key not in actual}
    result=fields({**legacy,**finalized},('status','created_at','started_at','finished_at','elapsed_seconds',
        'completed_epochs','requested_epochs','current_epoch','best_epoch','best_checkpoint_epoch',
        'completion_reason','completion_message',
        'quality_gate_reason','early_stopping_reason','training_outcome','snapshot_id','dataset_revision_id'))
    if task:
        current=task_to_public(task)
        result['status']=current['status']
        result.update(fields(current,('error',)))
        # The attempt that produced this report stays explicit instead of being
        # inferred from the newest row or from another attempt's record.
        if type(getattr(task,'attempt',None)) is int:
            result['attempt']=task.attempt
        if not result.get('finished_at'):
            result.update(fields(current,('finished_at',)))
    if result.get('elapsed_seconds') is None:
        telemetry=finalized.get('training_metrics') or {}
        duration=report.get('total_duration_seconds',telemetry.get('total_duration_seconds') if isinstance(telemetry,dict) else None)
        if type(duration) in (int,float):
            result['elapsed_seconds']=duration
    if result.get('best_epoch') is None:
        telemetry=finalized.get('training_metrics') or {}
        if isinstance(telemetry,dict):
            result.update(fields(telemetry,('best_epoch',)))
    if result.get('best_epoch') is None and history_source=='telemetry':
        # The same recorded telemetry that produced the curve also names the best
        # epoch; never infer it from the row order.
        recorded_best=telemetry_summary.get('best_epoch') if isinstance(telemetry_summary,dict) else None
        if type(recorded_best) is int:
            result['best_epoch']=recorded_best
    model_archive = report.get('model_archive') if isinstance(report.get('model_archive'), dict) else {}
    archived_best = model_archive.get('best') if isinstance(model_archive.get('best'), dict) else {}
    archived_best_binding = text(archived_best.get('identity')) or 'unrecorded'
    archived_best_epoch = archived_best.get('checkpoint_epoch')
    archived_best_epoch = archived_best_epoch if type(archived_best_epoch) is int else None
    if result.get('best_checkpoint_epoch') is None and isinstance(telemetry_summary,dict):
        # Historical fallback only: this is superseded below whenever the formal
        # report carries its own archived-weight binding.
        recorded_checkpoint=telemetry_summary.get('best_checkpoint_epoch')
        if type(recorded_checkpoint) is int:
            result['best_checkpoint_epoch']=recorded_checkpoint
    sample_distribution = {}
    snapshot_id = finalized.get('snapshot_id')
    if task and isinstance(snapshot_id, str) and len(snapshot_id) == 64 and all(c in '0123456789abcdef' for c in snapshot_id):
        project = Path(legacy_path).parent.parent.parent
        snapshot, _ = bounded_json(project / 'snapshots' / f'{snapshot_id}.json')
        sample_distribution = _split_sample_evidence(snapshot, snapshot_id)
    fixed_split = None
    if (payload.get('split_mode') or legacy.get('split_mode')) == 'fixed_zip_train_val_test':
        fixed_split = {'state': 'UNAVAILABLE'}
        ref = payload.get('input_freeze_ref')
        if isinstance(ref, str) and ref:
            try:
                from .task_runtime.payload_publications import EVIDENCE_REF
                from .training_tasks import _training_input_freeze_digest
                from .snapshots import snapshot_content_matches_identity
                if not EVIDENCE_REF.fullmatch(ref):
                    raise ValueError('unbound input evidence')
                frozen = artifacts.payload_reader.read_evidence_json(job_id, ref, max_bytes=2 * 1024 * 1024)
                binding = frozen.get('input_freeze_id')
                if (binding and binding == payload.get('input_freeze_id') == _training_input_freeze_digest(frozen)
                        and frozen.get('snapshot_id') == payload.get('snapshot_id')):
                    project = Path(legacy_path).parent.parent.parent
                    fixed_id = frozen['snapshot_id']
                    if not isinstance(fixed_id, str) or len(fixed_id) != 64 or any(c not in '0123456789abcdef' for c in fixed_id):
                        raise ValueError('invalid snapshot identity')
                    snapshot, _ = bounded_json(project / 'snapshots' / f'{fixed_id}.json')
                    if snapshot_content_matches_identity(snapshot, fixed_id) and frozen.get('zip_source_proof'):
                        sample_distribution = _split_sample_evidence(snapshot, fixed_id)
                        fixed_split = {'state': 'VERIFIED', 'input_freeze_id': binding,
                                       'sources': frozen['zip_source_proof']['jobs'], 'counts': snapshot['counts']}
            except (OSError, ValueError, TypeError, KeyError, PayloadPublicationError):
                pass
    def recorded_row(epoch):
        """The recorded row of one explicit epoch; never the last row by default."""
        if type(epoch) is not int:
            return None
        for row in reversed(original_history):
            if isinstance(row, dict) and row.get('epoch') == epoch:
                return row
        return None

    result['final_epoch'] = result.get('completed_epochs') if type(result.get('completed_epochs')) is int else None
    if result['final_epoch'] is None and str(result.get('status') or '').upper() in {
        'SUCCEEDED', 'PARTIAL_SUCCESS', 'FAILED', 'CANCELLED',
        'BLOCKED_BY_ENVIRONMENT', 'BLOCKED_BY_HARDWARE',
    }:
        # Same fallback the legacy version report already uses: a terminal task's
        # last recorded epoch is its final epoch. A running task stays None.
        if type(result.get('current_epoch')) is int:
            result['final_epoch'] = result['current_epoch']
    best = report.get('best_metrics')
    if isinstance(best, dict) and best:
        metric_source = 'report'
    else:
        # Prefer the epoch Ultralytics actually archived to best.pt; the stopping
        # epoch is only a fallback when no checkpoint identity was recorded.
        best = recorded_row(result.get('best_checkpoint_epoch') or result.get('best_epoch'))
        metric_source = 'history' if isinstance(best, dict) else 'missing'
    if model_archive and metric_source == 'report':
        # The report metrics were produced by validating the archived primary
        # file, so its identity must come from the checkpoint save evidence the
        # recorder wrote. Never borrow EarlyStopping's epoch for a new formal
        # task whose archive cannot be bound to a recorded save.
        if archived_best_epoch is not None and archived_best_binding in {
                'recorded_save', 'legacy_summary', 'final_validation_model',
                'post_save_rewrite'}:
            result['best_checkpoint_epoch'] = archived_best_epoch
            result['best_epoch_phase'] = text(archived_best.get('phase')) or result.get('best_epoch_phase')
        else:
            result['best_checkpoint_epoch'] = None
            warnings.append('归档权重未能绑定到已记录的 checkpoint 保存轮次，最佳归档轮次保持未知。')
    final_metrics = report.get('final_metrics')
    if not (isinstance(final_metrics, dict) and final_metrics):
        final_metrics = recorded_row(result.get('final_epoch'))
    # Timing is read from the existing durable/attempt records; wall time, active
    # training time and the latest attempt stay separate facts, and unknown
    # values stay None instead of being guessed.
    from .training_timing import timing_view
    task_status = str(getattr(getattr(task, 'status', None), 'value', '') or '')
    timing_runtime = {'status': task_status or text(legacy.get('status'))}
    finished_at = finalized.get('finished_at') or legacy.get('finished_at')
    if finished_at:
        timing_runtime['finished_at'] = finished_at
    timing_source = dict(legacy)
    for key in ('first_started_at', 'first_batch_at', 'training_attempts'):
        if finalized.get(key) is not None:
            timing_source[key] = finalized[key]
    timing = timing_view(timing_source, timing_runtime)
    timing_payload = {key: timing.get(key) for key in (
        'timing_status', 'first_started_at', 'wall_finished_at',
        'wall_elapsed_seconds', 'active_training_seconds',
        'active_training_seconds_complete', 'attempt_started_at',
        'attempt_elapsed_seconds', 'timing_observed_at',
    )}
    # The independent-Test sample diagnostics stay owned by the evaluation surface;
    # the report only exposes the recorded counts so a page never invents a sample.
    evaluation_summary = {}
    if isinstance(evaluation, dict):
        for key in ('status', 'image_count', 'ground_truth_box_count', 'prediction_box_count',
                    'error_sample_count', 'historical_independence'):
            if key in evaluation:
                evaluation_summary[key] = text(evaluation[key])
    # Checkpoint provenance: which recorded save the archived weights came from,
    # per phase, kept apart from the run's historical highest metric.
    telemetry_evidence = telemetry_summary if isinstance(telemetry_summary, dict) else {}
    phase_checkpoints = model_archive.get('phase_checkpoints') or telemetry_evidence.get('checkpoint_history') or []
    final_validations = model_archive.get('final_validations') or telemetry_evidence.get('final_validations') or []
    model_binding = {
        'basis': ('archived_checkpoint' if model_archive and metric_source == 'report'
                  else 'recorded_history' if metric_source == 'history' else 'none'),
        'identity': archived_best_binding if model_archive else None,
        'best': _checkpoint_binding_view(archived_best),
        'last': _checkpoint_binding_view(model_archive.get('last')),
        'archived_phase': text(model_archive.get('archived_phase')),
        'selection_rule': text(model_archive.get('selection_rule')),
        'history_best': fields(model_archive.get('history_best'), ('epoch', 'phase', 'fitness', 'basis')),
        'phase_checkpoints': _checkpoint_rows_view(phase_checkpoints)[-20:],
        'final_validations': _final_validation_rows_view(final_validations)[-10:],
        # The current attempt is the report's own identity; earlier attempts are
        # readable history and were already removed from the current attempt's
        # best/checkpoint facts by the recorder.
        'current_attempt': result.get('attempt'),
        'attempt_history': [
            fields(row, ('attempt', 'best_epoch', 'best_epoch_phase', 'best_epoch_fitness',
                         'best_checkpoint_epoch', 'best_checkpoint_phase',
                         'best_checkpoint_fitness'))
            for row in (telemetry_evidence.get('previous_attempts') or [])
            if isinstance(row, dict)
        ][-5:],
    }
    return {'state':state,'source':'DURABLE_FINALIZED' if committed else 'LEGACY_RECORDED',
        'message':'仅展示已记录结果，未生成完整报告' if state in ('PARTIAL','NOT_GENERATED') else '',
        'configuration':configuration,'actual_parameters':actual,'historical_parameters':historical,'result':result,'sample_distribution':sample_distribution,
        **({'fixed_zip_split': fixed_split} if fixed_split is not None else {}),
        'best_metrics':metrics(best) if isinstance(best,dict) and best else {},
        'best_checkpoint_epoch':result.get('best_checkpoint_epoch'),
        'model_binding':model_binding,
        'final_metrics':metrics(final_metrics) if isinstance(final_metrics,dict) and final_metrics else {},
        'metric_source':metric_source,
        'val_metrics':metrics(canonical['metrics']),'test_metrics':metrics(evaluation.get('metrics') if isinstance(evaluation,dict) else {}),
        'test_status':text(evaluation.get('status')) if isinstance(evaluation,dict) else None,
        'evaluation_summary':evaluation_summary,
        'credibility':fields(canonical.get('metric_credibility'),('status','level','message','reason','note','source')),
        'warnings':[value for value in warnings if value], 'quality_status':quality['status'],
        'timing':timing_payload,
        'history':history,'history_truncated':history_start>0 or history_start+history_limit<history_total,'history_total':history_total,'history_offset':history_start,'history_limit':history_limit,'history_has_next':history_start+history_limit<history_total,'history_source':history_source}
