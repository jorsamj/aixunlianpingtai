"""Incremental read projection over the existing worker-owned job history.

No task state is persisted here. File signatures invalidate cached JSON; callers
overlay current durable task truth on every read. A restart rebuilds the cache.
"""
from __future__ import annotations

import json
import math
import os
import threading
from pathlib import Path
from typing import Mapping

from .performance_diagnostics import count
from .task_runtime import TaskKind, TaskStatus

class TrainingHistoryProjection:
    def __init__(self):
        self._lock = threading.RLock()
        self._files = {}

    def read(self, jobs_dir: Path, loader, *, health=None):
        key = str(jobs_dir.resolve())
        with self._lock:
            previous = self._files.get(key, {})
            current = {}
            if jobs_dir.exists():
                # DirEntry.is_dir uses filesystem type information when present.
                # Keep each job's original stat signature; avoid allocating a
                # Path per unchanged row and construct one only for the loader.
                with os.scandir(jobs_dir) as children:
                    for child in children:
                        if not child.is_dir():
                            continue
                        path = os.path.join(child.path, 'job.json')
                        try:
                            stat = os.stat(path)
                        except FileNotFoundError:
                            continue
                        signature = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
                        old = previous.get(path)
                        if old is not None and old[0] == signature:
                            value = old[1]
                        else:
                            value = loader(Path(path))
                        if isinstance(value, dict) and value:
                            current[path] = (signature, value)
                        elif health is not None:
                            health['complete'] = False
            self._files[key] = current
            return [dict(value) for _signature, value in current.values()]

    def read_context(self, project_id: str, jobs_dir: Path, load_job, get_repository, *, health=None):
        rows = self.read(jobs_dir, load_job, health=health)
        repository = get_repository()
        retired = repository.deleted_task_ids(
            (row.get("task_id") or row.get("id") for row in rows), project_id=project_id,
        )
        rows = [row for row in rows if str(row.get("task_id") or row.get("id")) not in retired]
        durable = {}
        cursor = None
        while True:
            page = repository.list(project_id=project_id, kinds=(TaskKind.TRAINING,), limit=100, cursor=cursor)
            durable.update((task.task_id, task) for task in page.items)
            cursor = page.next_cursor
            if not cursor:
                break
        count("history_job_rows", len(rows))
        count("history_task_rows", len(durable))
        return rows, repository, durable

    def project_success_counts(self, project_id: str, rows, durable, read_payload):
        rows = [row for row in rows if not row.get("project_id") or str(row["project_id"]) == str(project_id)]
        identities = {str(row.get("task_id") or row.get("id") or "") for row in rows}
        for identity, task in durable.items():
            if identity in identities or task.status not in {TaskStatus.SUCCEEDED, TaskStatus.PARTIAL_SUCCESS} or not task.result_ref:
                continue
            payload = read_payload(identity, task)
            if isinstance(payload, dict):
                rows.append({**payload, "id": identity, "task_id": identity})
        return successful_training_counts(rows, {
            identity: {"status": task.status.value, "kind": task.kind.value, "result_ref": task.result_ref}
            for identity, task in durable.items()
        })


def successful_training_counts(rows, durable: Mapping | None = None):
    """Count distinct successful training identities, with verified evidence.

    Durable lifecycle wins over legacy labels. Pre-Durable success requires the
    historical artifact_verified contract. Unknown status/evidence fails closed.
    """
    counts = {}
    for _identity, algorithm_id, _row in _successful_training_rows(rows, durable or {}):
        counts[algorithm_id] = counts.get(algorithm_id, 0) + 1
    return counts


def _canonical_training_rows(rows):
    canonical = {}
    for row in rows:
        identity = str(row.get('task_id') or row.get('id') or '').strip()
        if not identity:
            continue
        old = canonical.get(identity)
        if old is None or str(row.get('id') or '') == identity:
            canonical[identity] = row
    return canonical


_DURABLE_SUCCESS = {'SUCCEEDED', 'PARTIAL_SUCCESS'}
_LEGACY_SUCCESS = _DURABLE_SUCCESS | {'DONE', 'FINISHED', 'COMPLETED', 'SUCCESS'}


def _successful_training_rows(rows, durable):
    for identity, row in _canonical_training_rows(rows).items():
        task = durable.get(identity)
        kind = str((task or {}).get('kind') or row.get('task_kind') or row.get('kind') or 'TRAINING').upper()
        if kind != 'TRAINING' or row.get('never_started'):
            continue
        algorithm_id = str(row.get('asset_algorithm_id') or row.get('algorithm_asset_id') or '').strip()
        if not algorithm_id:
            continue
        if task is not None:
            success = str(task.get('status') or '').upper() in _DURABLE_SUCCESS and bool(task.get('result_ref'))
        else:
            success = str(row.get('status') or '').upper() in _LEGACY_SUCCESS and row.get('artifact_verified') is True
        if success:
            yield identity, algorithm_id, row


def algorithm_training_totals(project_id, algorithm_id, rows, durable, artifacts, usage, *, complete=True):
    """Sum proven successful training. Missing coverage invalidates the affected totals."""
    from .training_timing import timing_view

    rows = _canonical_training_rows(row for row in rows if not row.get('project_id') or row['project_id'] == project_id)
    successful = {identity: task for identity, task in durable.items()
                  if task.status.value in _DURABLE_SUCCESS}
    # Most tasks already carry their owner in the job projection. Archived tasks
    # with missing job identity can recover it from their original creation payload.
    payload_reads = 0
    for identity, task in successful.items():
        row = rows.get(identity, {})
        if not (row.get('asset_algorithm_id') or row.get('algorithm_asset_id')):
            if payload_reads >= 8:
                complete = False
                continue
            payload_reads += 1
            try:
                payload = artifacts.read_json(identity, task.payload_ref, default={})
            except (OSError, ValueError):
                payload = {}
            owner = (payload.get('asset_algorithm_id') or payload.get('algorithm_asset_id')) if isinstance(payload, dict) else None
            if not owner:
                complete = False
                continue
            rows[identity] = dict(row, id=identity, task_id=identity, asset_algorithm_id=owner)
        if not task.result_ref:
            row = rows[identity]
            if algorithm_id in (row.get('asset_algorithm_id'), row.get('algorithm_asset_id')):
                complete = False
    for identity, row in rows.items():
        if (identity not in durable and str(row.get('status') or '').upper() in _LEGACY_SUCCESS
                and not row.get('never_started') and row.get('artifact_verified') is not True
                and algorithm_id in (row.get('asset_algorithm_id'), row.get('algorithm_asset_id'))):
            complete = False
    candidates = [(identity, row) for identity, owner, row in _successful_training_rows(rows.values(), {
        identity: {'status': task.status.value, 'kind': task.kind.value, 'result_ref': task.result_ref}
        for identity, task in durable.items()
    }) if owner == algorithm_id]
    result = dict(successful_training_count=len(candidates) if complete else None,
                  total_epochs=None, training_material_count=None, unique_training_material_count=None,
                  training_time_seconds=None)
    if not complete:
        return result

    epochs, active_seconds, snapshots = [], [], {}
    bytes_left = 16 * 1024 * 1024
    result_reads_left = 200
    for identity, row in candidates:
        task = durable.get(identity)
        if task:
            evidence = {}
            if bytes_left > 0 and result_reads_left > 0:
                result_reads_left -= 1
                try:
                    path = artifacts.artifact_path(identity, task.result_ref)
                    with path.open('rb') as stream:
                        limit = min(bytes_left, 2 * 1024 * 1024)
                        data = stream.read(limit + 1) if os.fstat(stream.fileno()).st_size <= limit else b''
                    bytes_left -= len(data)
                    if 0 < len(data) <= limit:
                        parsed = json.loads(data)
                        if isinstance(parsed, dict):
                            evidence = parsed
                except (OSError, ValueError):
                    pass
        else:
            evidence = row
        completed = evidence.get('completed_epochs')
        if type(completed) is int and completed > 0:
            epochs.append(completed)
        if isinstance(row.get('training_attempts'), list):
            timing = timing_view(row, {'status':task.status.value, 'attempt':task.attempt,
                                       'finished_at':task.finished_at} if task else None)
            seconds = timing['active_training_seconds']
            if timing['active_training_seconds_complete'] and seconds is not None and math.isfinite(seconds):
                active_seconds.append(seconds)
        counts = evidence.get('counts')
        train = counts.get('train') if isinstance(counts, dict) else None
        snapshot = evidence.get('snapshot_id')
        if isinstance(snapshot, str) and snapshot and type(train) is int and train > 0:
            snapshots[identity] = (snapshot, train)
    if len(epochs) == len(candidates):
        result['total_epochs'] = sum(epochs)
    if len(active_seconds) == len(candidates):
        result['training_time_seconds'] = sum(active_seconds)
    if len(snapshots) == len(candidates):
        sample_totals = usage.verified_train_totals(project_id, algorithm_id, snapshots)
        if sample_totals is not None:
            result['training_material_count'], result['unique_training_material_count'] = sample_totals
    return result
