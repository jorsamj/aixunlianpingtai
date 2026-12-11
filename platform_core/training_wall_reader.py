"""Read-only training wall projection. TaskRepository owns durable rows."""
import hashlib
import json

from .task_runtime import TaskKind, TaskStatus
from .training_reader_views import attach_version_refs, task_display


def priority(row):
    for field in ('canonical_queue_priority', 'queue_priority', 'priority'):
        value = row.get(field)
        if type(value) is int and 1 <= value <= 999:
            if field == 'canonical_queue_priority' or row.get('priority_scheme') == 'lower_number_first':
                return value
            return {100: 1, 80: 20, 50: 50}.get(value, max(1, 101-value))
    return None


def bucket(status):
    if status in ('RUNNING','PAUSING','PAUSED','RESUMING','STOPPING','CANCEL_REQUESTED','STARTING'):
        return 'running'
    if status in ('SUCCEEDED','PARTIAL_SUCCESS'):
        return 'completed'
    if status in ('FAILED','BLOCKED_BY_ENVIRONMENT','BLOCKED_BY_HARDWARE'):
        return 'failed'
    if status == 'CANCELLED':
        return 'stopped'
    return 'queued'


def fetch_wall(project, repository, artifacts, algorithms, jobs, *, kind, status, query,
               group, algorithm, priority_filter, limit, cursor):
    if kind not in ('', 'TRAINING', 'TRAINING_PREPARE'):
        raise ValueError('不支持的训练任务类型')
    if group not in ('', 'all', 'running', 'queued', 'completed', 'failed', 'stopped'):
        raise ValueError('不支持的训练状态分组')
    if status:
        TaskStatus(status)
    if priority_filter and (not priority_filter.isdecimal() or not 1 <= int(priority_filter) <= 999):
        raise ValueError('优先级超出范围')
    records = []
    after = None
    while True:
        page = repository.list(project_id=project, kinds=(TaskKind.TRAINING, TaskKind.TRAINING_PREPARE),
                               limit=100, cursor=after)
        records.extend(page.items)
        after = page.next_cursor
        if not after:
            break
        if len(records) >= 1200:
            raise OverflowError('项目任务超过训练列表聚合上限，请使用完整训练任务工作台')
    rows = {}
    aliases = {'DONE':'SUCCEEDED','FINISHED':'SUCCEEDED','COMPLETED':'SUCCEEDED','SUCCESS':'SUCCEEDED',
               'WAITING':'WAITING_RESOURCE','PENDING':'QUEUED','STOPPED':'CANCELLED','CANCELED':'CANCELLED'}
    for job in jobs(project):
        ident = str(job.get('task_id') or job.get('id') or '')
        if not ident or job.get('project_id') not in (None, '', project):
            continue
        state = str(job.get('task_status') or job.get('status') or '').upper()
        rows[ident] = dict(task_id=ident, project_id=project, kind='TRAINING', status=aliases.get(state,state),
                           legacy_only=True, report_job_id=ident, queue_priority=priority(job),
                           task_name=job.get('task_name') or job.get('run_name'),
                           algorithm_id=job.get('asset_algorithm_id') or job.get('algorithm_id'),
                           algorithm_name=job.get('asset_algorithm_name') or job.get('algorithm_name'),
                           version_id=job.get('auto_version_id') or job.get('version_id'),
                           progress_percent=job.get('progress_percent'), created_at=job.get('created_at'),
                           phase=job.get('task_stage'), resource_key=job.get('resource_key'))
    durable = [task_display(task, artifacts) for task in records]
    refs = {}
    for i in range(0,len(records),100):
        refs.update(algorithms.training_display_refs([task.task_id for task in records[i:i+100]]))
    positions = repository.resource_queue_positions(task.task_id for task in records if task.status == TaskStatus.QUEUED)
    for row in attach_version_refs(durable, refs):
        ident = row['task_id']
        prior = rows.get(ident, {})
        row['task_name'] = row.get('task_name') or prior.get('task_name')
        row['resource_queue_position'] = positions.get(ident)
        rows[ident] = row
    main = [r for r in rows.values() if r['kind'] == 'TRAINING']
    counts = dict(all=len(main), running=0, queued=0, completed=0, failed=0, stopped=0)
    for row in main:
        counts[bucket(row['status'])] += 1
    algorithms_found = {r['algorithm_id']: r.get('algorithm_name') or r['algorithm_id'] for r in rows.values() if r.get('algorithm_id')}
    needle = query.strip().casefold()
    matched = [r for r in rows.values() if r['kind'] == (kind or 'TRAINING')
               and (not group or group=='all' or bucket(r['status'])==group)
               and (not status or r['status']==status)
               and (not algorithm or r.get('algorithm_id')==algorithm)
               and (not priority_filter or str(r.get('queue_priority'))==priority_filter)
               and (not needle or any(needle in str(r.get(f) or '').casefold() for f in
                    ('task_id','task_name','algorithm_name','phase')))]
    matched.sort(key=lambda r: (str(r.get('created_at') or ''), r['task_id']), reverse=True)
    # Explicit positions are comparable only inside the same resource queue.
    slots = {}
    for index,row in enumerate(matched):
        if bucket(row['status']) == 'queued' and row.get('resource_key'):
            slots.setdefault(row['resource_key'], []).append(index)
    for indices in slots.values():
        ordered = sorted((matched[i] for i in indices), key=lambda r: (
            r.get('resource_queue_position') or float('inf'), r.get('queue_priority') or 50))
        for index,row in zip(indices,ordered):
            matched[index]=row
    scope = hashlib.sha256(json.dumps([project,kind,status,query,group,algorithm,priority_filter,limit]).encode()).hexdigest()[:20]
    def token(offset):
        return f'wall.{scope}.{offset}'
    offset = 0
    if cursor:
        parts = cursor.split('.')
        if len(parts)!=3 or parts[:2]!=['wall',scope] or not parts[2].isdecimal() or len(parts[2])>8:
            raise ValueError('分页游标与当前训练筛选不一致')
        offset = int(parts[2])
        if offset % limit:
            raise ValueError('训练分页游标无效')
        if matched:
            offset = min(offset, ((len(matched)-1)//limit)*limit)
        else:
            offset = 0
    priorities = sorted({r['queue_priority'] for r in rows.values() if r.get('queue_priority') is not None})
    return dict(ok=True, project_id=project, items=matched[offset:offset+limit], total=len(matched),
                offset=offset, counts=counts, algorithms=algorithms_found, priorities=priorities,
                previous_cursor=token(offset-limit) if offset else None,
                next_cursor=token(offset+limit) if offset+limit<len(matched) else None,
                filter_options=dict(status=[s.value for s in TaskStatus],kind=['TRAINING','TRAINING_PREPARE']))

