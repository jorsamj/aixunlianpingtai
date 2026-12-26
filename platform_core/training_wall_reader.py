"""Read-only training wall projection. TaskRepository owns durable rows."""
import hashlib
import json
import sqlite3
from contextlib import closing

from .task_runtime import TaskKind, TaskStatus
from .training_reader_views import attach_version_refs, task_wall_display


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


_KINDS = (TaskKind.TRAINING, TaskKind.TRAINING_PREPARE)
_ALIASES = {
    'DONE': 'SUCCEEDED', 'FINISHED': 'SUCCEEDED', 'COMPLETED': 'SUCCEEDED', 'SUCCESS': 'SUCCEEDED',
    'WAITING': 'WAITING_RESOURCE', 'PENDING': 'QUEUED', 'STOPPED': 'CANCELLED', 'CANCELED': 'CANCELLED',
}
_COLUMNS = (
    'task_id', 'kind', 'status', 'stage_group', 'algorithm_id', 'algorithm_name',
    'priority', 'created_at', 'resource_key', 'durable_queued', 'queue_rank', 'search_text', 'body',
)
_UPSERT = f"INSERT OR REPLACE INTO wall VALUES ({','.join('?' for _ in _COLUMNS)})"


def _legacy_row(project, job):
    identity = str(job.get('task_id') or job.get('id') or '')
    if not identity or job.get('project_id') not in (None, '', project):
        return None
    state = str(job.get('task_status') or job.get('status') or '').upper()
    return dict(
        task_id=identity, project_id=project, kind='TRAINING', status=_ALIASES.get(state, state),
        legacy_only=True, report_job_id=identity, queue_priority=priority(job),
        task_name=job.get('task_name') or job.get('run_name'),
        algorithm_id=job.get('asset_algorithm_id') or job.get('algorithm_id'),
        algorithm_name=job.get('asset_algorithm_name') or job.get('algorithm_name'),
        version_id=job.get('auto_version_id') or job.get('version_id'),
        progress_percent=job.get('progress_percent'), created_at=job.get('created_at'),
        phase=job.get('task_stage'), resource_key=job.get('resource_key'),
    )


def _record(row, task=None):
    search = '\n'.join(str(row.get(key) or '').casefold()
                       for key in ('task_id', 'task_name', 'algorithm_name', 'phase'))
    return (
        row['task_id'], row['kind'], row['status'], bucket(row['status']),
        row.get('algorithm_id'), row.get('algorithm_name'), row.get('queue_priority'),
        row.get('created_at') or '', row.get('resource_key') or '',
        int(task is not None and task.status is TaskStatus.QUEUED),
        task.queue_rank if task is not None else 0, search, json.dumps(row, ensure_ascii=False),
    )


def _read_projection(database, project, repository, artifacts, algorithms, jobs):
    # Request-local projection. It is discarded after the GET; only existing
    # TaskRepository rows, legacy summaries and version references supply facts.
    database.execute("""CREATE TABLE wall (
        task_id TEXT PRIMARY KEY, kind TEXT, status TEXT, stage_group TEXT,
        algorithm_id TEXT, algorithm_name TEXT, priority INTEGER, created_at TEXT,
        resource_key TEXT, durable_queued INTEGER, queue_rank INTEGER, search_text TEXT, body TEXT
    )""")
    database.executemany(_UPSERT, (_record(row) for job in jobs(project)
                                   if (row := _legacy_row(project, job)) is not None))
    after = None
    while True:
        page = repository.list(project_id=project, kinds=_KINDS, limit=100, cursor=after)
        ids = [task.task_id for task in page.items]
        if ids:
            marks = ','.join('?' for _ in ids)
            legacy = {item[0]: json.loads(item[1]) for item in database.execute(
                f"SELECT task_id, body FROM wall WHERE task_id IN ({marks})", ids)}
            refs = algorithms.training_display_refs(ids)
            durable = attach_version_refs([task_wall_display(task, artifacts) for task in page.items], refs)
            for row in durable:
                row['task_name'] = row.get('task_name') or legacy.get(row['task_id'], {}).get('task_name')
            database.executemany(_UPSERT, (_record(row, task) for row, task in zip(durable, page.items)))
        after = page.next_cursor
        if not after:
            break


def _page_rows(database, where, params, limit, offset):
    # Assign the original date-ordered slots to queue members ordered by the
    # repository comparator. Members of other resource queues keep their slots.
    return database.execute(f"""WITH matched AS (
        SELECT *, CASE WHEN stage_group='queued' THEN resource_key ELSE '' END AS queue_key
          FROM wall WHERE {where}
    ), slots AS (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY queue_key ORDER BY created_at DESC, task_id DESC) AS slot
          FROM matched
    ), ordered_queue AS (
        SELECT task_id, body, queue_key, ROW_NUMBER() OVER (PARTITION BY queue_key ORDER BY
            durable_queued DESC, COALESCE(priority,50), queue_rank DESC,
            CASE WHEN durable_queued=1 THEN created_at END,
            CASE WHEN durable_queued=1 THEN task_id END,
            created_at DESC, task_id DESC) AS slot
          FROM matched WHERE queue_key<>''
    )
    SELECT COALESCE(ordered_queue.body, slots.body)
      FROM slots LEFT JOIN ordered_queue USING (queue_key, slot)
     ORDER BY slots.created_at DESC, slots.task_id DESC LIMIT ? OFFSET ?""", (*params, limit, offset))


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
    scope = hashlib.sha256(json.dumps([project, kind, status, query, group, algorithm,
                                      priority_filter, limit]).encode()).hexdigest()[:20]

    def token(offset):
        return f'wall.{scope}.{offset}'

    offset = 0
    if cursor:
        parts = cursor.split('.')
        if len(parts) != 3 or parts[:2] != ['wall', scope] or not parts[2].isascii() or not parts[2].isdecimal() or len(parts[2]) > 8:
            raise ValueError('分页游标与当前训练筛选不一致')
        offset = int(parts[2])
        if offset % limit:
            raise ValueError('训练分页游标无效')

    filters = (
        ('kind=?', kind or 'TRAINING'), ('stage_group=?', group if group != 'all' else ''),
        ('status=?', status), ('algorithm_id=?', algorithm),
        ('priority=?', int(priority_filter) if priority_filter else ''),
        ('instr(search_text, ?) > 0', query.strip().casefold()),
    )
    where = ' AND '.join(condition for condition, value in filters if value != '')
    params = [value for _, value in filters if value != '']
    counts = dict(all=0, running=0, queued=0, completed=0, failed=0, stopped=0)
    with closing(sqlite3.connect("")) as database:
        _read_projection(database, project, repository, artifacts, algorithms, jobs)
        for name, count in database.execute("SELECT stage_group,COUNT(*) FROM wall WHERE kind='TRAINING' GROUP BY stage_group"):
            counts[name] = count
            counts['all'] += count
        names = dict(database.execute("""SELECT algorithm_id, COALESCE(MAX(NULLIF(algorithm_name,'')),algorithm_id)
                                        FROM wall WHERE algorithm_id IS NOT NULL AND algorithm_id<>''
                                        GROUP BY algorithm_id ORDER BY algorithm_id"""))
        priorities = [row[0] for row in database.execute("SELECT DISTINCT priority FROM wall WHERE priority IS NOT NULL ORDER BY priority")]
        total = database.execute(f"SELECT COUNT(*) FROM wall WHERE {where}", params).fetchone()[0]
        offset = min(offset, ((total - 1) // limit) * limit) if total else 0
        items = [json.loads(row[0]) for row in _page_rows(database, where, params, limit, offset)]
    positions = repository.resource_queue_positions(row['task_id'] for row in items
                                                    if not row.get('legacy_only') and row.get('persisted_status') == 'QUEUED')
    for row in items:
        if not row.get('legacy_only'):
            row['resource_queue_position'] = positions.get(row['task_id'])
    return dict(ok=True, project_id=project, items=items, total=total, offset=offset, counts=counts,
                algorithms=names, priorities=priorities, previous_cursor=token(offset - limit) if offset else None,
                next_cursor=token(offset + limit) if offset + limit < total else None,
                filter_options=dict(status=[s.value for s in TaskStatus], kind=[kind.value for kind in _KINDS]))
