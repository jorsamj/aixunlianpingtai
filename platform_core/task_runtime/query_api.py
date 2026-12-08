"""Read-only v62 task HTTP boundary; execution and persistence retain their owners."""
import re
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from filelock import FileLock, Timeout
from platform_core.task_runtime import TaskKind, TaskStatus, WorkerInstanceService, task_to_public
from platform_core.task_runtime.repository import TERMINAL_STATUSES
from ..algorithm_repository import open_algorithm_repository


def create_task_query_router(
    get_project: Callable,
    shared_task_repository: Callable,
    shared_task_artifacts: Callable,
    algorithms_file: Callable,
    _runtime_task_for_project: Callable,
    actor_resolver: Callable | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v62/projects/{project_id}/tasks")
    def list_unified_runtime_tasks(
        project_id: str,
        kind: Optional[str] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=100),
        cursor: Optional[str] = Query(default=None),
        reader_view: bool = False, status: str = '', query: str = '',
    ):
        get_project(project_id)
        if reader_view:
            from platform_core.training_reader_views import task_display,attach_version_refs
            try:
                kinds=(TaskKind.TRAINING,TaskKind.TRAINING_PREPARE) if not kind else (TaskKind(str(kind).upper()),)
                if any(item not in (TaskKind.TRAINING,TaskKind.TRAINING_PREPARE) for item in kinds):raise ValueError('只读训练中心仅支持训练及准备任务')
                statuses=(TaskStatus(status),) if status else None
                page=shared_task_repository().list(project_id=project_id,kinds=kinds,statuses=statuses,task_query=query,limit=limit,cursor=cursor)
            except ValueError as error:raise HTTPException(422,detail=str(error)) from error
            rows=[task_display(task,shared_task_artifacts()) for task in page.items]
            refs=open_algorithm_repository(algorithms_file(project_id)).training_display_refs([task.task_id for task in page.items])
            return {'ok':True,'project_id':project_id,'items':attach_version_refs(rows,refs),'next_cursor':page.next_cursor,'filter_options':{'status':[item.value for item in TaskStatus],'kind':[TaskKind.TRAINING.value,TaskKind.TRAINING_PREPARE.value]}}
        kinds = None
        if kind:
            try:
                kinds = (TaskKind(str(kind).strip().upper()),)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=f"未知任务类型：{kind}") from error
        repository = shared_task_repository()
        try:
            page = repository.list(project_id=project_id, kinds=kinds, limit=limit, cursor=cursor)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        queue_positions = repository.resource_queue_positions(
            task.task_id for task in page.items if task.status is TaskStatus.QUEUED
        )
        needs_queue_evidence = any(
            task.status is TaskStatus.QUEUED
            and task.kind is not TaskKind.TRAINING
            for task in page.items
        )
        worker_runtime = None
        queued_candidates = None
        if needs_queue_evidence:
            worker_runtime = WorkerInstanceService(repository).list_runtime()
            queued_candidates = repository.queued_candidates()
        return {
            "items": [
                task_to_public(
                    task, repository,
                    queue_positions=queue_positions,
                    worker_runtime=worker_runtime,
                    queued_candidates=queued_candidates,
                )
                for task in page.items
            ],
            "next_cursor": page.next_cursor,
        }


    @router.get("/api/v62/projects/{project_id}/tasks/summary")
    def unified_runtime_task_summary(project_id: str, days: int = Query(default=7, ge=1, le=30)):
        """Bounded training status aggregation for one project and a short window."""
        get_project(project_id)
        from datetime import datetime, timedelta, timezone
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        repository = shared_task_repository()
        # Preparation tasks are reported separately: a prepare task is not an
        # independent training run, so the two must never be summed into one trend.
        training = repository.summary(project_id, since=since, kinds=(TaskKind.TRAINING,))
        prepare = repository.summary(project_id, since=since, kinds=(TaskKind.TRAINING_PREPARE,))
        return {
            "ok": True, "project_id": project_id, "window_days": days, "since": since,
            "counts": training, "total": sum(training.values()),
            "prepare_counts": prepare, "prepare_total": sum(prepare.values()),
            "kinds": [TaskKind.TRAINING.value, TaskKind.TRAINING_PREPARE.value],
        }

    @router.get("/api/v62/projects/{project_id}/tasks/{task_id}")
    def get_unified_runtime_task(project_id: str, task_id: str, reader_view: bool=False):
        if reader_view:
            from platform_core.training_reader_views import task_display,attach_version_refs
            task=_runtime_task_for_project(project_id,task_id)
            if task.kind not in (TaskKind.TRAINING,TaskKind.TRAINING_PREPARE):raise HTTPException(404,detail='训练任务不存在')
            rows=attach_version_refs([task_display(task,shared_task_artifacts(),detail=True)],open_algorithm_repository(algorithms_file(project_id)).training_display_refs([task_id]))
            if task.kind is TaskKind.TRAINING:
                child = shared_task_repository().get(f'trainprep_{task_id}')
                if child and child.project_id == project_id and child.kind is TaskKind.TRAINING_PREPARE:
                    rows[0]['related_task_id'] = child.task_id
            elif parent_id := rows[0].pop('related_task_id', None):
                parent = shared_task_repository().get(parent_id)
                if parent and parent.project_id == project_id and parent.kind is TaskKind.TRAINING:
                    rows[0]['related_task_id'] = parent_id
            return {'ok':True,'project_id':project_id,'task':rows[0]}
        repository = shared_task_repository()
        return task_to_public(_runtime_task_for_project(project_id, task_id), repository)


    @router.get("/api/v62/projects/{project_id}/training-create-recovery/{task_id}")
    def training_create_recovery(
        project_id: str, task_id: str, algorithm_id: str = Query(..., min_length=1, max_length=160),
    ):
        """Resolve the formal outcome of one client-side training-create receipt.

        A plain task-detail 404 is not proof that creation never happened. This
        consults the task, its tombstone, its TRAINING_PREPARE child and the
        formal training-admission reservation owner before allowing release.
        """
        get_project(project_id)
        task_id = str(task_id or "").strip()
        algorithm_id = str(algorithm_id or "").strip()
        if not re.fullmatch(r"train_[A-Za-z0-9]+", task_id):
            raise HTTPException(404, detail="训练创建回执不存在")
        repository = shared_task_repository()
        artifacts = shared_task_artifacts()
        task = repository.get(task_id)
        tombstone = repository.deleted_task_identity(task_id)
        child = repository.get(f"trainprep_{task_id}")
        prepare_status = str(child.status.value if child is not None else "")
        prepare_terminal = child is None or child.status in TERMINAL_STATUSES

        if task is not None:
            if task.project_id != project_id or task.kind is not TaskKind.TRAINING:
                raise HTTPException(404, detail="训练创建回执不存在")
            payload_loaded = True
            try:
                payload = artifacts.read_json(task_id, task.payload_ref, default={}) or {}
            except Exception:
                payload_loaded = False
                payload = {}
            if not payload_loaded:
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id, "state": "unknown",
                    "can_clear_pending": False, "reuse_task_id": True,
                    "message": "任务存在但无法核对原请求算法身份，暂不解除保护",
                    "prepare_status": prepare_status,
                }
            if str(payload.get("algorithm_asset_id") or "") != algorithm_id:
                raise HTTPException(404, detail="训练创建回执不存在")
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "created",
                "can_clear_pending": True, "reuse_task_id": True,
                "message": "训练任务已创建", "task": task_to_public(task, repository),
                "prepare_status": prepare_status,
            }

        if tombstone is not None:
            if str(tombstone.get("project_id") or "") != project_id or str(tombstone.get("kind") or "") != TaskKind.TRAINING.value:
                raise HTTPException(404, detail="训练创建回执不存在")
            payload_ref = str(tombstone.get("payload_ref") or "")
            try:
                payload = artifacts.read_json(task_id, payload_ref, default={}) if payload_ref else {}
            except Exception:
                payload = {}
            if str((payload or {}).get("algorithm_asset_id") or "") != algorithm_id:
                raise HTTPException(404, detail="训练创建回执不存在")
            active_admission = False
            admission_error = ""
            try:
                from platform_core.algorithm_repository import open_retirement_mutation_store
                retirement, scope = open_retirement_mutation_store(algorithms_file(project_id))
                rows = [row for row in retirement.reservation_list(
                    **scope, algorithm_id=algorithm_id, unresolved_only=True,
                ) if row.get("owner") == f"training-create:{task_id}"]
                active_admission = bool(rows)
            except Exception as error:
                admission_error = str(error)
            if not prepare_terminal:
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id, "state": "in_progress",
                    "can_clear_pending": False, "reuse_task_id": False,
                    "message": "原训练任务已删除，但 TRAINING_PREPARE 子任务仍未完成，不能解除保护",
                    "prepare_status": prepare_status,
                }
            if active_admission or admission_error:
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id, "state": "in_progress" if active_admission else "unknown",
                    "can_clear_pending": False, "reuse_task_id": False,
                    "message": ("原训练任务已删除，但正式受理预约仍未释放"
                                if active_admission else "无法核对正式受理预约状态，暂不解除保护"),
                    "prepare_status": prepare_status,
                }
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "deleted",
                "can_clear_pending": True, "reuse_task_id": False,
                "deleted_at": str(tombstone.get("deleted_at") or ""),
                "message": "原训练任务已删除，可以重新创建训练任务；请使用新的任务 ID",
                "prepare_status": prepare_status,
            }

        # No current task and no tombstone: only release when neither the formal
        # admission owner nor an active prepare child claims this identity.
        try:
            from platform_core.algorithm_repository import open_retirement_mutation_store
            retirement, scope = open_retirement_mutation_store(algorithms_file(project_id))
            rows = [row for row in retirement.reservation_list(
                **scope, algorithm_id=algorithm_id, unresolved_only=True,
            ) if row.get("owner") == f"training-create:{task_id}"]
        except Exception:
            rows = [{"state": "UNKNOWN"}]
        if rows:
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "in_progress",
                "can_clear_pending": False, "reuse_task_id": True,
                "message": "训练创建仍在正式受理中，请稍后再次核验",
                "prepare_status": prepare_status,
            }
        if child is not None:
            if child.project_id != project_id or child.kind is not TaskKind.TRAINING_PREPARE:
                raise HTTPException(404, detail="训练创建回执不存在")
            if prepare_terminal:
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id, "state": "not_created",
                    "can_clear_pending": True, "reuse_task_id": True,
                    "message": "原训练主任务不存在，关联准备任务已结束，可以重新提交",
                    "prepare_status": prepare_status,
                }
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "in_progress",
                "can_clear_pending": False, "reuse_task_id": True,
                "message": "关联准备任务仍在执行，不能确认原创建未成功",
                "prepare_status": prepare_status,
            }
        return {
            "ok": True, "project_id": project_id, "task_id": task_id,
            "algorithm_id": algorithm_id, "state": "not_created",
            "can_clear_pending": False, "release_required": True, "reuse_task_id": False,
            "message": "后端未发现原任务，但必须先在创建锁内退役该任务身份，才能安全重新提交",
            "prepare_status": "",
        }

    @router.post("/api/v62/projects/{project_id}/training-create-recovery/{task_id}/release")
    def release_training_create_identity(
        project_id: str, task_id: str, request: Request,
        algorithm_id: str = Query(..., min_length=1, max_length=160),
    ):
        """Retire an uncreated planned identity under the same lock as POST.

        A delayed POST may arrive after the client timed out. This acquires the
        per-task formal creation lock, rechecks every durable owner and writes
        the tombstone before the browser is allowed to generate a new ID.
        """
        import re

        get_project(project_id)
        if actor_resolver is not None:
            actor_resolver(request, project_id)
        task_id = str(task_id or "").strip()
        algorithm_id = str(algorithm_id or "").strip()
        if not re.fullmatch(r"train_[A-Za-z0-9]+", task_id):
            raise HTTPException(404, detail="训练创建回执不存在")
        project_root = Path(algorithms_file(project_id)).parent
        locks_dir = project_root.parent.parent / "task_runtime" / "training_create_locks"
        locks_dir.mkdir(parents=True, exist_ok=True)
        repository = shared_task_repository()
        artifacts = shared_task_artifacts()
        try:
            with FileLock(str(locks_dir / f"{task_id}.lock"), timeout=5):
                task = repository.get(task_id)
                if task is not None:
                    if task.project_id != project_id or task.kind is not TaskKind.TRAINING:
                        raise HTTPException(404, detail="训练创建回执不存在")
                    return {
                        "ok": True, "project_id": project_id, "task_id": task_id,
                        "algorithm_id": algorithm_id, "state": "created",
                        "can_clear_pending": True, "reuse_task_id": True,
                        "message": "训练任务已创建", "task": task_to_public(task, repository),
                    }
                tombstone = repository.deleted_task_identity(task_id)
                if tombstone is not None:
                    if (str(tombstone.get("project_id") or "") != project_id
                            or str(tombstone.get("kind") or "") != TaskKind.TRAINING.value):
                        raise HTTPException(404, detail="训练创建回执不存在")
                    payload = {}
                    if tombstone.get("payload_ref"):
                        try:
                            payload = artifacts.read_json(task_id, str(tombstone["payload_ref"]), default={})
                        except Exception:
                            payload = {}
                    if payload and str(payload.get("algorithm_asset_id") or "") != algorithm_id:
                        raise HTTPException(404, detail="训练创建回执不存在")
                    return {
                        "ok": True, "project_id": project_id, "task_id": task_id,
                        "algorithm_id": algorithm_id, "state": "deleted",
                        "can_clear_pending": True, "reuse_task_id": False,
                        "deleted_at": str(tombstone.get("deleted_at") or ""),
                        "message": "原训练任务已删除，可以重新创建训练任务；请使用新的任务 ID",
                    }
                child = repository.get(f"trainprep_{task_id}")
                if child is not None and child.status not in TERMINAL_STATUSES:
                    return {
                        "ok": True, "project_id": project_id, "task_id": task_id,
                        "algorithm_id": algorithm_id, "state": "in_progress",
                        "can_clear_pending": False, "reuse_task_id": False,
                        "message": "关联准备任务仍在执行，不能退役该创建身份",
                    }
                try:
                    from platform_core.algorithm_repository import open_retirement_mutation_store
                    retirement, scope = open_retirement_mutation_store(algorithms_file(project_id))
                    rows = [row for row in retirement.reservation_list(
                        **scope, algorithm_id=algorithm_id, unresolved_only=True,
                    ) if row.get("owner") == f"training-create:{task_id}"]
                except Exception:
                    rows = [{"state": "UNKNOWN"}]
                if rows:
                    return {
                        "ok": True, "project_id": project_id, "task_id": task_id,
                        "algorithm_id": algorithm_id, "state": "in_progress",
                        "can_clear_pending": False, "reuse_task_id": False,
                        "message": "训练创建仍在正式受理中，不能退役该创建身份",
                    }
                try:
                    repository.record_legacy_deletion(task_id, project_id)
                except ValueError:
                    return {
                        "ok": True, "project_id": project_id, "task_id": task_id,
                        "algorithm_id": algorithm_id, "state": "in_progress",
                        "can_clear_pending": False, "reuse_task_id": False,
                        "message": "任务身份在核验期间发生变化，请再次查询",
                    }
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id, "state": "released",
                    "can_clear_pending": True, "reuse_task_id": False,
                    "retired_task_id": task_id,
                    "message": "原创建身份已退役，可以重新创建训练任务；请使用新的任务 ID",
                }
        except Timeout:
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "in_progress",
                "can_clear_pending": False, "reuse_task_id": False,
                "message": "原创建请求仍持有创建锁，请稍后再次核验",
            }

    return router
