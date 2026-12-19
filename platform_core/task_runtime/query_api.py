"""Read-only v62 task HTTP boundary; execution and persistence retain their owners."""
import json
import re
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from filelock import FileLock, Timeout
from platform_core.task_runtime import TaskKind, TaskStatus, WorkerInstanceService, task_to_public
from platform_core.task_runtime.repository import TERMINAL_STATUSES
from ..algorithm_repository import open_algorithm_repository, open_retirement_mutation_store


def create_task_query_router(
    get_project: Callable,
    shared_task_repository: Callable,
    shared_task_artifacts: Callable,
    algorithms_file: Callable,
    _runtime_task_for_project: Callable,
    actor_resolver: Callable | None = None,
    training_jobs: Callable | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v62/projects/{project_id}/tasks")
    def list_unified_runtime_tasks(
        project_id: str,
        kind: Optional[str] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=100),
        cursor: Optional[str] = Query(default=None),
        reader_view: bool = False, status: str = '', query: str = '',
        wall_view: bool = False, group: str = '', algorithm: str = '', priority: str = '',
    ):
        get_project(project_id)
        if reader_view and wall_view:
            from platform_core.training_wall_reader import fetch_wall
            try:
                return fetch_wall(project_id, shared_task_repository(), shared_task_artifacts(),
                                  open_algorithm_repository(algorithms_file(project_id)), training_jobs,
                                  kind=kind or '', status=status, query=query, group=group,
                                  algorithm=algorithm, priority_filter=priority, limit=limit, cursor=cursor)
            except ValueError as error:
                raise HTTPException(422, detail=str(error)) from error
            except OverflowError as error:
                raise HTTPException(409, detail=str(error)) from error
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

    @router.get("/api/v62/projects/{project_id}/tasks/{task_id}/model-initialization")
    def get_task_model_initialization(project_id: str, task_id: str):
        """The verified model-initialization receipt of one training task.

        Historic tasks never had a receipt: that is a normal answer, not an error,
        and it is never synthesized. The artifact belongs to the task owner's
        scope, which is why the project binding is checked first.
        """
        task = _runtime_task_for_project(project_id, task_id)
        if task.kind is not TaskKind.TRAINING:
            raise HTTPException(status_code=404, detail='该任务不是训练任务')
        artifacts = shared_task_artifacts()
        from platform_core.training_transfer_plan import (
            TRANSFER_CONTRACT_DECISION_CORRUPT,
            TRANSFER_CONTRACT_DECISION_HISTORICAL,
            TRANSFER_CONTRACT_DECISION_MISSING,
            TRANSFER_CONTRACT_DECISION_PAYLOAD_UNAVAILABLE,
            TransferInitializationError,
            TransferPlanError,
            transfer_contract_decision,
            verify_initialization_receipt,
        )

        def read_json_safely(reference):
            try:
                return artifacts.read_json(task_id, reference, default=None)
            except Exception:  # noqa: BLE001 - an unreadable artifact is absent evidence
                return None

        # Whether this task requires a plan is decided by its *frozen payload*
        # contract, not by whether a JSON file happens to exist.
        frozen_payload = read_json_safely(str(getattr(task, "payload_ref", "") or ""))
        plan_payload = read_json_safely("model-transfer-plan.json")
        decision = transfer_contract_decision(
            frozen_payload if isinstance(frozen_payload, dict) else None,
            plan_payload if isinstance(plan_payload, dict) else None,
            # A training task always has a frozen payload; failing to read it is an
            # evidence error, never proof that this is a historic task.
            payload_readable=isinstance(frozen_payload, dict))
        decision_status = str(decision.get("status") or "")
        managed = decision_status != TRANSFER_CONTRACT_DECISION_HISTORICAL
        plan = decision.get("plan") if decision_status == (
            "managed") else None
        # Only formally bound evidence: this task's own artifact, or the result
        # reference the task actually committed. Directories are never scanned to
        # guess which generation "looks newest".
        receipt = read_json_safely("model-initialization.json")
        source = "task_artifact"
        if not isinstance(receipt, dict):
            result_ref = str(getattr(task, "result_ref", "") or "").strip()
            payload = read_json_safely(result_ref) if result_ref else None
            if isinstance(payload, dict) and isinstance(payload.get("model_initialization"), dict):
                receipt = payload["model_initialization"]
                source = "task_result"
        verification = {'valid': False, 'code': ''}
        if decision_status in {TRANSFER_CONTRACT_DECISION_MISSING,
                               TRANSFER_CONTRACT_DECISION_CORRUPT,
                               TRANSFER_CONTRACT_DECISION_PAYLOAD_UNAVAILABLE}:
            # A managed task whose plan is missing or inconsistent never becomes a
            # historic task, even if it has no receipt yet.
            verification = {'valid': False,
                            'code': str(decision.get("code") or "TRANSFER_PLAN_INVALID")}
        elif isinstance(receipt, dict):
            try:
                verify_initialization_receipt(
                    receipt, task_id=task_id, plan=plan,
                    execution_attempt=(int(getattr(task, "attempt", 0) or 0)
                                       if managed else None),
                    require_attempt=managed,
                )
                verification = {'valid': True, 'code': ''}
            except (TransferInitializationError, TransferPlanError) as error:
                verification = {'valid': False, 'code': error.code}
        status = _model_initialization_status(task, plan, receipt, verification,
                                              managed=managed)
        return {
            'ok': True, 'task_id': task_id, 'status': status,
            'available': isinstance(receipt, dict),
            'source': source if isinstance(receipt, dict) else '',
            'receipt': receipt if isinstance(receipt, dict) else None,
            'verification': verification if isinstance(receipt, dict) else
            {'valid': False, 'code': verification.get('code')
             or 'TRANSFER_RECEIPT_MISSING'},
            'plan': _public_plan_summary(plan),
            'contract': {'status': decision_status,
                         'source': str(decision.get('source') or '')},
            'project_id': project_id,
            'attempt': int(getattr(task, 'attempt', 0) or 0),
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


    def _training_create_retirement_marker(tombstone):
        raw = tombstone.get("task_json") if isinstance(tombstone, dict) else None
        if not raw:
            return {}
        try:
            value = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            return {}
        if not isinstance(value, dict):
            return {}
        marker = value.get("training_create_retirement")
        return marker if isinstance(marker, dict) else {}

    def _training_create_admission_rows(project_id, algorithm_id, task_id):
        try:
            retirement, scope = open_retirement_mutation_store(algorithms_file(project_id))
            rows = [row for row in retirement.reservation_list(
                **scope, algorithm_id=algorithm_id, unresolved_only=True,
            ) if row.get("owner") == f"training-create:{task_id}"]
            return rows, ""
        except Exception as error:
            return [], str(error)

    def _training_create_recovery_identity(project_id, task_id, algorithm_id):
        """Single formal owner for GET recovery and POST release.

        Every branch verifies project, algorithm, task kind and the prepare/
        admission owners. Release consumes this answer and may not bypass a
        protected state.
        """
        repository = shared_task_repository()
        artifacts = shared_task_artifacts()
        task = repository.get(task_id)
        tombstone = repository.deleted_task_identity(task_id)
        child = repository.get(f"trainprep_{task_id}")
        prepare_status = str(child.status.value if child is not None else "")
        prepare_terminal = child is None or child.status in TERMINAL_STATUSES
        if child is not None and (
            child.project_id != project_id or child.kind is not TaskKind.TRAINING_PREPARE
        ):
            raise HTTPException(404, detail="训练创建回执不存在")

        if task is not None:
            if task.project_id != project_id or task.kind is not TaskKind.TRAINING:
                raise HTTPException(404, detail="训练创建回执不存在")
            try:
                payload = artifacts.read_json(task_id, task.payload_ref, default={}) or {}
            except Exception:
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
            if (str(tombstone.get("project_id") or "") != project_id
                    or str(tombstone.get("kind") or "") != TaskKind.TRAINING.value):
                raise HTTPException(404, detail="训练创建回执不存在")
            payload = {}
            payload_ref = str(tombstone.get("payload_ref") or "")
            if payload_ref:
                try:
                    payload = artifacts.read_json(task_id, payload_ref, default={}) or {}
                except Exception:
                    payload = {}
            payload_algorithm = str((payload or {}).get("algorithm_asset_id") or "")
            marker = _training_create_retirement_marker(tombstone)
            marker_algorithm = str(marker.get("algorithm_asset_id") or "")
            identity_algorithm = payload_algorithm or marker_algorithm
            if not identity_algorithm or identity_algorithm != algorithm_id:
                raise HTTPException(404, detail="训练创建回执不存在")
            if child is not None and (
                child.project_id != project_id or child.kind is not TaskKind.TRAINING_PREPARE
            ):
                raise HTTPException(404, detail="训练创建回执不存在")
            if not prepare_terminal:
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id, "state": "in_progress",
                    "can_clear_pending": False, "reuse_task_id": False,
                    "message": "原训练任务已删除，但 TRAINING_PREPARE 子任务仍未完成，不能解除保护",
                    "prepare_status": prepare_status,
                }
            rows, admission_error = _training_create_admission_rows(project_id, algorithm_id, task_id)
            if rows or admission_error:
                return {
                    "ok": True, "project_id": project_id, "task_id": task_id,
                    "algorithm_id": algorithm_id,
                    "state": "in_progress" if rows else "unknown",
                    "can_clear_pending": False, "reuse_task_id": False,
                    "message": ("原训练任务已删除，但正式受理预约仍未释放"
                                if rows else "无法核对正式受理预约状态，暂不解除保护"),
                    "prepare_status": prepare_status,
                }
            retirement_reason = str(marker.get("reason") or "TRAINING_TASK_DELETED")
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "deleted",
                "can_clear_pending": True, "reuse_task_id": False,
                "deleted_at": str(tombstone.get("deleted_at") or ""),
                "retirement_reason": retirement_reason,
                "message": "原训练任务已删除，可以重新创建训练任务；请使用新的任务 ID",
                "prepare_status": prepare_status,
            }

        if child is not None and (
            child.project_id != project_id or child.kind is not TaskKind.TRAINING_PREPARE
        ):
            raise HTTPException(404, detail="训练创建回执不存在")
        rows, admission_error = _training_create_admission_rows(project_id, algorithm_id, task_id)
        if rows or admission_error:
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id,
                "state": "in_progress" if rows else "unknown",
                "can_clear_pending": False, "reuse_task_id": False,
                "message": ("训练创建仍在正式受理中，请稍后再次核验"
                            if rows else "无法核对正式受理预约状态，暂不解除保护"),
                "prepare_status": prepare_status,
            }
        if child is not None and not prepare_terminal:
            return {
                "ok": True, "project_id": project_id, "task_id": task_id,
                "algorithm_id": algorithm_id, "state": "in_progress",
                "can_clear_pending": False, "reuse_task_id": False,
                "message": "关联准备任务仍在执行，不能确认原创建未完成",
                "prepare_status": prepare_status,
            }
        return {
            "ok": True, "project_id": project_id, "task_id": task_id,
            "algorithm_id": algorithm_id, "state": "not_created",
            "can_clear_pending": False, "release_required": True, "reuse_task_id": False,
            "message": "后端未发现原任务，但必须先在创建锁内退役该任务身份，才能安全重新提交",
            "prepare_status": "",
        }

    @router.get("/api/v62/projects/{project_id}/training-create-recovery/{task_id}")
    def training_create_recovery(
        project_id: str, task_id: str, algorithm_id: str = Query(..., min_length=1, max_length=160),
    ):
        """Resolve the formal outcome of one client-side training-create receipt."""
        get_project(project_id)
        task_id = str(task_id or "").strip()
        algorithm_id = str(algorithm_id or "").strip()
        if not re.fullmatch(r"train_[A-Za-z0-9]+", task_id):
            raise HTTPException(404, detail="训练创建回执不存在")
        return _training_create_recovery_identity(project_id, task_id, algorithm_id)

    @router.post("/api/v62/projects/{project_id}/training-create-recovery/{task_id}/release")
    def release_training_create_identity(
        project_id: str, task_id: str, request: Request,
        algorithm_id: str = Query(..., min_length=1, max_length=160),
    ):
        """Retire an uncreated planned identity under the same lock as POST.

        GET and release share one decision owner. Release can retire only the
        not_created state; created/deleted/in_progress/unknown answers are
        returned unchanged, so release cannot bypass a protected state.
        """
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
        try:
            with FileLock(str(locks_dir / f"{task_id}.lock"), timeout=5):
                decision = _training_create_recovery_identity(project_id, task_id, algorithm_id)
                if decision.get("state") != "not_created":
                    return decision
                marker = {
                    "training_create_retirement": {
                        "project_id": project_id,
                        "algorithm_asset_id": algorithm_id,
                        "task_id": task_id,
                        "reason": "UNCREATED_IDENTITY_RELEASED",
                        "request_identity": f"training-create-recovery:{task_id}",
                    }
                }
                try:
                    shared_task_repository().record_legacy_deletion(
                        task_id, project_id, task_json=marker,
                    )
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
                    "retirement_reason": "UNCREATED_IDENTITY_RELEASED",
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


def _public_plan_summary(plan):
    """Small, UI-facing projection of a frozen transfer plan (never the rows)."""
    if not isinstance(plan, dict) or not plan:
        return None
    source = plan.get("source") or {}
    target = plan.get("target") or {}
    classes = plan.get("classes") or []
    mapped = sum(1 for row in classes if str((row or {}).get("status")) == "mapped")
    return {
        "plan_digest": str(plan.get("plan_digest") or ""),
        "requested_strategy": str(plan.get("requested_strategy") or ""),
        "resolved_strategy": str(plan.get("resolved_strategy") or ""),
        "source_label": str(source.get("label") or source.get("asset_id") or ""),
        "source_kind": str(source.get("kind") or ""),
        "source_nc": int(source.get("nc") or 0),
        "target_nc": int(target.get("nc") or 0),
        "mapped_class_count": mapped,
        "new_class_count": len(classes) - mapped,
    }


def _model_initialization_status(task, plan, receipt, verification, *, managed=None):
    """One formal status for the initialization evidence of one task.

    Nothing is animated and nothing is invented: a status only advances when the
    durable task/attempt or a verified receipt proves it. ``managed`` is the frozen
    contract's own verdict; when it is True a missing plan is an evidence error,
    never a historic task.
    """
    status = str(getattr(getattr(task, "status", None), "value", "") or "").upper()
    terminal = status in {"SUCCEEDED", "PARTIAL_SUCCESS", "FAILED", "CANCELLED"}
    if managed is None:
        managed = plan is not None
    if managed and plan is None:
        # The task declared a plan contract that is missing or unusable.
        return "invalid_evidence"
    if isinstance(receipt, dict):
        receipt_status = str(receipt.get("status") or "")
        if receipt_status != "verified":
            return "failed"
        if verification.get("valid"):
            return "verified"
        return "invalid_evidence"
    if plan is None:
        # No managed plan was frozen for this task: it predates the contract.
        return "historical" if terminal else "pending"
    if status == "FAILED":
        return "failed"
    if status in {"SUCCEEDED", "PARTIAL_SUCCESS"}:
        # A completed managed task must have evidence; if it does not, that is a
        # real gap, not history.
        return "invalid_evidence"
    if status == "CANCELLED":
        return "pending"
    if status == "RUNNING":
        return "initializing"
    return "pending"
