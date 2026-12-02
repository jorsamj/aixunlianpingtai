"""Scheduler adapter for explicitly injected, isolated version retirement."""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Mapping

from filelock import FileLock

from .errors import PlatformError
from .task_runtime import TaskKind, TaskRecord, TaskStatus
from .task_runtime.payload_publications import PayloadPublicationIdentity, VERSION_REF
from .version_retirement_cleanup import cleanup_progress, execute_isolated_retirement_cleanup
from .version_retirement_service import execute_prepared_retirement
from .version_retirement_store import ISOLATED_TASK_OWNER_PREFIX, PREPARE_CONTRACT, RECOVERABLE_EXECUTION_STAGES, _parse_ts


class IsolatedVersionRetirementHandler:
    """The isolated Scheduler must register this handler explicitly."""

    resource_key = "version.retirement.isolated"

    def __init__(self, store, scope, *, send, read, asset_owner):
        self.store = store
        self.scope = dict(scope)
        self.send = send
        self.read = read
        self.asset_owner = asset_owner

    @staticmethod
    def task_id(project_id: str, operation_id: str) -> str:
        digest = hashlib.sha256(json.dumps([project_id, operation_id], separators=(",", ":")).encode()).hexdigest()
        return ISOLATED_TASK_OWNER_PREFIX + digest

    @staticmethod
    def lease_owner(task_id: str, attempt: int) -> str:
        return f"{task_id}:attempt-{attempt}"

    def _bound_operation(self, project_id: str, operation_id: str):
        operation = self.store.get_operation(**self.scope, operation_id=operation_id)
        plan = operation.get("plan") or operation.get("plan_json") or {}
        if operation["project_id"] != project_id or plan.get("contract") != PREPARE_CONTRACT:
            raise ValueError("isolated retirement Task and PREPARED plan do not match")
        return operation, plan

    @classmethod
    def _request(cls, task, artifacts):
        if (task.kind is not TaskKind.EXTERNAL_ALGORITHM_CLEANUP or task.resource_key != cls.resource_key
                or VERSION_REF.fullmatch(task.payload_ref) is None):
            raise ValueError("isolated retirement task identity is invalid")
        request = artifacts.read_payload_version(task.task_id, task.payload_ref).data
        operation_id = request.get("operation_id") if isinstance(request, Mapping) else None
        if not isinstance(operation_id, str) or task.task_id != cls.task_id(task.project_id, operation_id):
            raise ValueError("isolated retirement operation identity is invalid")
        return request

    @staticmethod
    def _admission_lock(artifacts, task_id: str):
        return FileLock(str(artifacts.artifact_path(task_id, "retirement-admission.lock")), timeout=5)

    def enqueue(self, repository, artifacts, *, project_id: str, operation_id: str):
        """Submit one immutable request for an explicitly prepared isolated operation."""
        task_id = self.task_id(project_id, operation_id)
        with self._admission_lock(artifacts, task_id):
            operation, _ = self._bound_operation(project_id, operation_id)
            request = {"operation_id":operation_id, "request_fingerprint":operation["request_fingerprint"]}
            existing = repository.get(task_id)
            if existing is not None:
                if existing.project_id != project_id or self._request(existing, artifacts) != request:
                    raise ValueError("existing isolated retirement Task has a different request")
                return existing
            if not self._owns_prepared_admission(operation, task_id):
                raise ValueError("isolated PREPARED operation is not assigned to this Task")
            return self._create_task(repository, artifacts, task_id, project_id, request)

    def _owns_prepared_admission(self, operation, task_id: str) -> bool:
        return (operation["stage"] == "PREPARED" and operation["gate_state"] == "RETIRING"
                and operation["lease_owner"] == self.lease_owner(task_id, 1))

    def _create_task(self, repository, artifacts, task_id, project_id, request):
        identity = PayloadPublicationIdentity(
            task_id=task_id, project_id=project_id, kind=TaskKind.EXTERNAL_ALGORITHM_CLEANUP.value,
            phase="create", expected_ref="", expected_parent_attempt=0, intent=request,
        )
        payload = artifacts.prepare_payload_publication(identity, request)
        return repository.create(TaskRecord.new(task_id, project_id, TaskKind.EXTERNAL_ALGORITHM_CLEANUP,
                                                payload.version.payload_ref, self.resource_key), artifacts=artifacts)

    def recover_pending_admissions(self, repository, artifacts, *, project_id: str, limit: int = 20) -> list[str]:
        """Restore missing isolated Tasks from expired, first-attempt PREPARED operations."""
        scoped_project = self.scope.get("project_id") or self.store.project_id
        if project_id != scoped_project:
            return []
        limit = max(1, min(int(limit), 50))
        recovered = []
        after = ""
        while len(recovered) < limit:
            page = self.store.expired_task_admissions(**self.scope, after=after, limit=limit)
            if not page:
                break
            for operation_id in page:
                task_id = self.task_id(project_id, operation_id)
                if repository.get(task_id) is not None:
                    continue
                with self._admission_lock(artifacts, task_id):
                    if repository.get(task_id) is not None or repository.is_deleted(task_id):
                        continue
                    try:
                        operation, _ = self._bound_operation(project_id, operation_id)
                        if not self._owns_prepared_admission(operation, task_id):
                            continue
                        expires = _parse_ts(operation["lease_expires_at"], field="lease_expires_at")
                        if expires > _parse_ts(self.store._now(), field="clock"):
                            continue
                    except (PlatformError, ValueError):
                        continue
                    request = {"operation_id": operation_id, "request_fingerprint": operation["request_fingerprint"]}
                    self._create_task(repository, artifacts, task_id, project_id, request)
                    recovered.append(task_id)
                    if len(recovered) == limit:
                        break
            after = page[-1]
        return recovered

    def requeue_expired(self, repository, artifacts, *, project_id: str, limit: int = 20) -> list[str]:
        """Requeue partially completed isolated Tasks after their operation lease expires."""
        limit = max(1, min(int(limit), 50))
        requeued = []
        cursor = None
        while len(requeued) < limit:
            page = repository.list(project_id=project_id, kinds=(TaskKind.EXTERNAL_ALGORITHM_CLEANUP,),
                                   statuses=(TaskStatus.PARTIAL_SUCCESS,), task_query=ISOLATED_TASK_OWNER_PREFIX,
                                   limit=limit, cursor=cursor)
            for candidate in page.items:
                if candidate.resource_key != self.resource_key:
                    continue
                with self._admission_lock(artifacts, candidate.task_id):
                    task = repository.get(candidate.task_id)
                    if task is None or task.status is not TaskStatus.PARTIAL_SUCCESS or task.project_id != project_id:
                        continue
                    try:
                        request = self._request(task, artifacts)
                        operation, plan = self._bound_operation(project_id, request["operation_id"])
                        stage = operation["stage"]
                        if (operation["request_fingerprint"] != request.get("request_fingerprint")
                                or not operation["lease_owner"].startswith(f"{task.task_id}:attempt-")):
                            continue
                        if stage != "COMPLETED":
                            if stage not in RECOVERABLE_EXECUTION_STAGES:
                                continue
                            if (stage in {"ASSET_CLEANUP_PENDING", "CLEANED"} and
                                    (self.asset_owner is None or "isolated_cleanup_inventory" not in plan)):
                                continue
                            if _parse_ts(operation["lease_expires_at"], field="lease_expires_at") > _parse_ts(self.store._now(), field="clock"):
                                continue
                    except (PlatformError, OSError, ValueError):
                        # Missing or corrupt evidence must not re-admit the task.
                        continue
                    try:
                        repository.retry(task.task_id)
                    except ValueError:
                        # A concurrent claim or retry already took ownership.
                        continue
                    requeued.append(task.task_id)
                    if len(requeued) == limit:
                        break
            cursor = page.next_cursor
            if cursor is None:
                break
        return requeued

    def run(self, context):
        task = context.task

        def assert_execution():
            current = context.assert_current_execution()
            if current is not None and current.status is TaskStatus.CANCEL_REQUESTED:
                raise InterruptedError("isolated retirement task cancelled")

        with self._admission_lock(context.artifacts, task.task_id):
            assert_execution()
            request = self._request(task, context.artifacts)
            operation_id = request["operation_id"]
            operation, plan = self._bound_operation(task.project_id, operation_id)
            if operation["request_fingerprint"] != request.get("request_fingerprint"):
                raise ValueError("isolated retirement Task and PREPARED plan do not match")

        blocker = None
        if operation["stage"] not in {"COMPLETED", "CANCELLED"}:
            owner = self.lease_owner(task.task_id, task.attempt)
            if not operation["lease_owner"].startswith(f"{task.task_id}:attempt-"):
                raise ValueError("isolated PREPARED operation is not assigned to this Task")
            live = _parse_ts(operation["lease_expires_at"], field="lease_expires_at") > _parse_ts(self.store._now(), field="clock")
            if operation["lease_owner"] != owner or not live:
                try:
                    operation = self.store.acquire_lease(**self.scope, operation_id=operation_id, owner=owner,
                                                         fence_token=uuid.uuid4().hex)
                except PlatformError as error:
                    if error.code != "RETIREMENT_LEASE_HELD":
                        raise
                    blocker = error.code
            if blocker is None:
                execution = {"operation_id":operation_id, "owner":owner, "token":operation["fence_token"],
                             "assert_execution":assert_execution}
                operation = execute_prepared_retirement(self.store, self.scope, **execution, send=self.send, read=self.read)
                if (operation["stage"] in {"ASSET_CLEANUP_PENDING", "CLEANED"} and self.asset_owner is not None
                        and "isolated_cleanup_inventory" in plan):
                    try:
                        operation = execute_isolated_retirement_cleanup(self.store, self.scope, **execution, asset_owner=self.asset_owner)
                    except PlatformError as error:
                        if error.code not in {
                            "RETIREMENT_CLEANUP_RESULT_UNKNOWN", "RETIREMENT_CLEANUP_IDENTITY_UNKNOWN",
                            "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN", "RETIREMENT_CLEANUP_RETENTION_UNPROVEN",
                        }:
                            raise
                        blocker = error.code
                        operation = self.store.get_operation(**self.scope, operation_id=operation_id)

        assert_execution()
        stage = operation["stage"]
        ref = "retirement-result.json"
        context.artifacts.atomic_write_json(task.task_id, ref, {
            "operation_id":operation_id, "project_id":task.project_id, "stage":stage,
            "cleanup_progress":cleanup_progress(operation),
        })
        if stage == "COMPLETED":
            return TaskStatus.SUCCEEDED, ref
        if stage == "CANCELLED":
            return TaskStatus.CANCELLED, ref
        return TaskStatus.PARTIAL_SUCCESS, ref, blocker or stage

    recover = run
