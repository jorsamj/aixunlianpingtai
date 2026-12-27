"""Incremental read projection over the existing worker-owned job history.

No task state is persisted here. File signatures invalidate cached JSON; callers
overlay current durable task truth on every read. A restart rebuilds the cache.
"""
from __future__ import annotations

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

    def read(self, jobs_dir: Path, loader):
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
            self._files[key] = current
            return [dict(value) for _signature, value in current.values()]

    def read_context(self, project_id: str, jobs_dir: Path, load_job, get_repository):
        rows = self.read(jobs_dir, load_job)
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
    durable = durable or {}
    canonical = {}
    for row in rows:
        identity = str(row.get('task_id') or row.get('id') or '').strip()
        if not identity:
            continue
        old = canonical.get(identity)
        if old is None or str(row.get('id') or '') == identity:
            canonical[identity] = row
    counts = {}
    for identity, row in canonical.items():
        task = durable.get(identity)
        kind = str((task or {}).get('kind') or row.get('task_kind') or row.get('kind') or 'TRAINING').upper()
        if kind != 'TRAINING' or row.get('never_started'):
            continue
        algorithm_id = str(row.get('asset_algorithm_id') or row.get('algorithm_asset_id') or '').strip()
        if not algorithm_id:
            continue
        if task is not None:
            success = str(task.get('status') or '').upper() in {'SUCCEEDED', 'PARTIAL_SUCCESS'} and bool(task.get('result_ref'))
        else:
            success = str(row.get('status') or '').upper() in {'DONE', 'FINISHED', 'COMPLETED', 'SUCCESS', 'SUCCEEDED', 'PARTIAL_SUCCESS'} and row.get('artifact_verified') is True
        if success:
            counts[algorithm_id] = counts.get(algorithm_id, 0) + 1
    return counts
