from __future__ import annotations

import logging
import sqlite3
import threading
import random
import time
from datetime import datetime, timezone
from collections.abc import Mapping

from .models import TaskKind, TaskStatus
from .worker import ExecutionFencedError, TaskHandler, WorkerContext
from .sqlite_busy import is_sqlite_busy
from ..performance_diagnostics import mark as performance_mark


logger = logging.getLogger(__name__)


class HardwareUnavailableError(RuntimeError):
    pass


class Scheduler:
    def __init__(
        self,
        repository,
        artifacts,
        worker_id: str,
        handlers: Mapping[TaskKind, TaskHandler],
        capabilities: set[str],
        lease_seconds: int = 30,
        poll_seconds: float = 0.25,
        gpu_resources=None,
        worker_instance=None,
        maintenance=None,
        maintenance_seconds: float = 30.0,
    ):
        self.repository = repository
        self.artifacts = artifacts
        self.worker_id = str(worker_id)
        self.handlers = dict(handlers)
        self.capabilities = set(capabilities)
        self.lease_seconds = max(3, int(lease_seconds))
        self.poll_seconds = max(0.05, float(poll_seconds))
        self.gpu_resources = gpu_resources
        self.worker_instance = worker_instance
        self.maintenance = maintenance
        self.maintenance_seconds = max(1.0, float(maintenance_seconds))
        self._maintenance_wake = threading.Event()
        self._active_context = None
        self._service_stop = None
        if self.gpu_resources is None and TaskKind.TRAINING in self.handlers:
            from ..gpu_resources import GPUResourceManager
            self.gpu_resources = GPUResourceManager(repository, artifacts)

    def _renew_lease(self, context: WorkerContext, stop: threading.Event) -> None:
        interval = max(1.0, self.lease_seconds / 3)
        while not stop.wait(interval):
            if self._service_stop is not None and self._service_stop.is_set():
                context.mark_lease_lost()
                context.terminate_bound_process()
                return
            try:
                context.heartbeat()
            except ExecutionFencedError as error:
                self._log_lease_failure(context, error)
                context.terminate_bound_process()
                return
            except Exception as error:
                # If the Worker cannot prove that its lease was renewed (for
                # example because the local task DB became unavailable), fail
                # closed. Continuing a child process would reopen split-brain
                # execution once another Worker can recover the expired task.
                self._log_lease_failure(context, error)
                context.mark_lease_lost()
                context.terminate_bound_process()
                return

    @staticmethod
    def _is_transient_sqlite_error(error: BaseException) -> bool:
        return is_sqlite_busy(error)

    @classmethod
    def _lease_failure_classification(cls, error: BaseException) -> str:
        current: BaseException | None = error
        while current is not None:
            if cls._is_transient_sqlite_error(current):
                return "database_unavailable"
            current = current.__cause__
        if isinstance(error, ExecutionFencedError):
            return "ownership_changed_or_expired"
        return "renewal_error"

    def _log_lease_failure(self, context: WorkerContext, error: BaseException) -> None:
        logger.error(
            "task lease renewal failed task_id=%s kind=%s worker=%s generation=%s "
            "stage=%s classification=%s error_type=%s error=%s observed_at=%s",
            context.task.task_id,
            context.task.kind.value,
            self.worker_id,
            context.execution_generation,
            str(getattr(context, "diagnostic_stage", "") or "unknown"),
            self._lease_failure_classification(error),
            type(error).__name__,
            str(error),
            datetime.now(timezone.utc).isoformat(),
        )

    def _reap_before_claim(self) -> None:
        reaper = getattr(self.repository, "reap_expired_processes", None)
        if callable(reaper):
            reaper()
        # Empty kind sets return before claim recovery; legacy repositories may
        # not recover on claim at all. Keep their explicit maintenance path.
        if not self.handlers or getattr(self.repository, "claim_recovers_expired", False) is not True:
            self.repository.release_expired()

    @staticmethod
    def _finish_if_owned(
        context: WorkerContext,
        status: TaskStatus,
        result_ref: str | None = None,
        *,
        error: str | None = None,
    ) -> None:
        try:
            context.finish(status, result_ref, error=error)
        except ExecutionFencedError:
            context.terminate_bound_process()

    @classmethod
    def _finish_cancel_if_safe(
        cls,
        context: WorkerContext,
        current=None,
    ) -> bool:
        try:
            observed = current or context.assert_current_execution()
        except ExecutionFencedError:
            context.terminate_bound_process()
            return False
        if context.task.kind is TaskKind.ANNOTATION_FORMAL_BULK:
            # The next lease reconciles persisted evidence, including after a
            # process exit. Generic finish cannot certify this task's GT journal.
            return False
        if observed is None or observed.status is not TaskStatus.CANCEL_REQUESTED:
            return False
        if not cls._cleanup_bound_process_if_needed(
            context,
            observed,
            stage="cancelling",
            current_item="正在确认训练进程已安全停止",
        ):
            return False
        if context.task.kind is TaskKind.TRAINING:
            try:
                context.heartbeat(current_item="训练已取消")
            except ExecutionFencedError:
                context.terminate_bound_process()
                return False
        cls._finish_if_owned(context, TaskStatus.CANCELLED)
        return True

    @staticmethod
    def _has_bound_process(observed) -> bool:
        return (
            observed.process_pid is not None
            and observed.process_create_time is not None
            and bool(str(observed.process_command_hash or "").strip())
        )

    _cancel_wait_started: dict[str, float] = {}

    @classmethod
    def _cleanup_bound_process_if_needed(
        cls,
        context: WorkerContext,
        observed,
        *,
        stage: str,
        current_item: str,
    ) -> bool:
        if cls._has_bound_process(observed) and not context.terminate_bound_process():
            # Keep status, lease and GPU reservation intact. Lease recovery will
            # continue exact process cleanup; publishing any terminal state here
            # could admit the next GPU task while the previous process is alive.
            task_id = str(getattr(context.task, "task_id", "") or "")
            cancel_grace = 60.0
            unverified_stage, verifying_stage = "cancelling_unverified", "cancelling"
            try:
                from platform_core.training_tasks import (
                    CANCEL_STAGE_UNVERIFIED,
                    CANCEL_STAGE_VERIFYING,
                    training_cancel_verification_grace_seconds,
                )
                cancel_grace = training_cancel_verification_grace_seconds()
                unverified_stage = CANCEL_STAGE_UNVERIFIED
                verifying_stage = CANCEL_STAGE_VERIFYING
            except Exception:
                pass
            started = cls._cancel_wait_started.setdefault(task_id, time.monotonic())
            elapsed = time.monotonic() - started
            try:
                context.heartbeat(
                    stage=unverified_stage if elapsed > cancel_grace else verifying_stage,
                    current_item=(
                        "cancel requested; process stop is not verified, "
                        "task lease and GPU are kept for safety"
                        if elapsed > cancel_grace
                        else current_item
                    ),
                )
            except ExecutionFencedError:
                pass
            return False
        task_id = str(getattr(context.task, "task_id", "") or "")
        if task_id:
            cls._cancel_wait_started.pop(task_id, None)
        return True

    @staticmethod
    def _failure_current_item(
        context: WorkerContext,
        status: TaskStatus,
        error: Exception,
    ) -> str:
        fallback = f"{type(error).__name__}: {error}"
        if context.task.kind is not TaskKind.TRAINING:
            return fallback
        try:
            evidence = context.artifacts.read_json(
                context.task.task_id,
                "failure.json",
                default={},
            )
        except (ExecutionFencedError, OSError, ValueError, TypeError):
            evidence = {}
        if not isinstance(evidence, Mapping):
            return fallback
        for key in ("completion_error", "recovery_error", "last_job_message"):
            value = str(evidence.get(key) or "").strip()
            if value:
                return value
        if status is TaskStatus.BLOCKED_BY_HARDWARE:
            return fallback
        if status is TaskStatus.BLOCKED_BY_ENVIRONMENT:
            return fallback
        return fallback

    @classmethod
    def _finish_error_or_cancel(
        cls,
        context: WorkerContext,
        status: TaskStatus,
        error: Exception,
    ) -> None:
        try:
            current = context.assert_current_execution()
        except ExecutionFencedError:
            context.terminate_bound_process()
            return
        if context.task.kind is TaskKind.ANNOTATION_FORMAL_BULK:
            logger.warning("Formal bulk task %s stopped before reconciliation: %s",
                           context.task.task_id, error, exc_info=True)
            return
        if current is not None and current.status is TaskStatus.CANCEL_REQUESTED:
            cls._finish_cancel_if_safe(context, current)
            return
        if current is not None and not cls._cleanup_bound_process_if_needed(
            context,
            current,
            stage="process_cleanup_blocked",
            current_item=f"任务异常，正在确认训练进程已安全停止：{type(error).__name__}: {error}",
        ):
            return
        terminal_item = cls._failure_current_item(context, status, error)
        try:
            context.heartbeat(current_item=terminal_item)
        except ExecutionFencedError:
            context.terminate_bound_process()
            return
        cls._finish_if_owned(context, status, error=f"{type(error).__name__}: {error}")

    def run_once(self) -> bool:
        self._reap_before_claim()
        if self.gpu_resources is not None:
            self.gpu_resources.refresh()
        performance_mark("worker.claim_begin")
        lease = self.repository.claim_next(
            self.worker_id,
            tuple(self.handlers),
            self.capabilities,
            self.lease_seconds,
            admission=self.gpu_resources.admit if self.gpu_resources else None,
        )
        if lease is None:
            return False
        performance_mark("worker.task_claimed", {
            "task_id": str(lease.task.task_id), "attempt": int(lease.task.attempt),
            "kind": str(lease.task.kind.value),
        })

        context = WorkerContext(
            lease.task,
            lease,
            self.repository,
            self.artifacts,
            lease_seconds=self.lease_seconds,
            service_stop=self._service_stop,
        )
        self._active_context = context
        if self._service_stop is not None and self._service_stop.is_set():
            context.mark_lease_lost()
            context.terminate_bound_process()
            self._active_context = None
            return False
        handler = self.handlers[lease.task.kind]
        formal_bulk = lease.task.kind is TaskKind.ANNOTATION_FORMAL_BULK
        stop_renewal = threading.Event()
        renewal = threading.Thread(
            target=self._renew_lease,
            args=(context, stop_renewal),
            name=f"task-lease-{lease.task.task_id}",
            daemon=True,
        )
        renewal.start()
        try:
            if formal_bulk:
                from ..annotation_bulk_commit import reconcile_worker_bulk_formal_cancel

                if reconcile_worker_bulk_formal_cancel(context, self.artifacts):
                    return True
            if lease.task.kind is TaskKind.TRAINING and not lease.task.resource_key.startswith("training:remote:"):
                assignment = self.gpu_resources.assignment(lease)
                context.artifacts.atomic_write_json(lease.task.task_id, "assignment.json", assignment)
            recovered = lease.task.attempt > 1 or bool(context.load_checkpoint())
            outcome = handler.recover(context) if recovered else handler.run(context)
            if formal_bulk:
                # The dedicated ANNOTATION_FORMAL_BULK handler verifies the GT
                # receipts/journal and publishes its own terminal state. Generic
                # finish() must never certify this task's formal GT journal.
                return True
            # Most handlers return (status, result_ref). A handler that has a
            # durable, sanitized failure reason may also return a third value.
            # Preserve it instead of publishing a terminal FAILED task with
            # error=NULL after every individual item failed.
            if len(outcome) == 3:
                status, result_ref, outcome_error = outcome
            else:
                status, result_ref = outcome
                outcome_error = None
            current = context.assert_current_execution()
            if current is not None and current.status is TaskStatus.CANCEL_REQUESTED:
                self._finish_cancel_if_safe(context, current)
            else:
                if lease.task.kind is TaskKind.TRAINING and status in {
                    TaskStatus.SUCCEEDED,
                    TaskStatus.PARTIAL_SUCCESS,
                }:
                    context.heartbeat(current_item="训练完成，结果已归档")
                context.finish(status, result_ref, error=outcome_error)
        except ExecutionFencedError:
            # Never let a stale generation publish FAILED/SUCCEEDED over the
            # execution that replaced it. Bound child processes are terminated
            # by exact PID/create_time/command-hash identity.
            context.terminate_bound_process()
        except InterruptedError as error:
            if context.lease_lost:
                context.terminate_bound_process()
            else:
                try:
                    current = context.assert_current_execution()
                except ExecutionFencedError:
                    context.terminate_bound_process()
                else:
                    if current is not None and current.status is TaskStatus.CANCEL_REQUESTED:
                        self._finish_cancel_if_safe(context, current)
                    else:
                        self._finish_error_or_cancel(context, TaskStatus.FAILED, error)
        except HardwareUnavailableError as error:
            self._finish_error_or_cancel(context, TaskStatus.BLOCKED_BY_HARDWARE, error)
        except EnvironmentError as error:
            self._finish_error_or_cancel(context, TaskStatus.BLOCKED_BY_ENVIRONMENT, error)
        except sqlite3.OperationalError as error:
            if self._is_transient_sqlite_error(error):
                # The execution outcome is uncertain while SQLite is busy.
                # Leave the lease-owned task RUNNING so the normal expiry and
                # recovery path can reclaim it; publishing FAILED would turn a
                # transient control-plane outage into a material business error.
                self._log_lease_failure(context, error)
                context.mark_lease_lost()
                context.terminate_bound_process()
            else:
                self._finish_error_or_cancel(context, TaskStatus.FAILED, error)
        except Exception as error:
            self._finish_error_or_cancel(context, TaskStatus.FAILED, error)
        finally:
            stop_renewal.set()
            renewal.join(timeout=max(1.0, self.lease_seconds / 3 + 0.5))
            if context.lease_lost:
                context.terminate_bound_process()
            self._maintenance_wake.set()
            self._active_context = None
        return True

    def serve_forever(self, stop: threading.Event | None = None) -> None:
        stop_event = stop or threading.Event()
        self._service_stop = stop_event
        renewal_stop = threading.Event()
        renewal = None
        maintenance_thread = None
        instance_error = []
        def fence_active():
            context = self._active_context
            if context is not None:
                context.mark_lease_lost()
                context.terminate_bound_process()
        if callable(self.maintenance):
            def maintain() -> None:
                while not renewal_stop.is_set() and not stop_event.is_set():
                    self._maintenance_wake.clear()
                    try:
                        self.maintenance()
                    except Exception:
                        # Maintenance cannot stop execution or lease ownership.
                        pass
                    self._maintenance_wake.wait(self.maintenance_seconds)
            maintenance_thread = threading.Thread(target=maintain, name="task-workspace-maintenance", daemon=True)
            maintenance_thread.start()
        if self.worker_instance is not None:
            def renew_instance() -> None:
                interval = max(1.0, self.worker_instance.lease_seconds / 3)
                while not renewal_stop.wait(interval):
                    try:
                        self.worker_instance.renew()
                    except PermissionError:
                        logger.error("worker instance ownership lost worker=%s", self.worker_id)
                        stop_event.set()
                        fence_active()
                        return
                    except Exception as error:
                        # renew() already exhausted its confirmed lease window;
                        # never extend authority locally while SQLite is busy.
                        logger.exception("worker instance renewal failed worker=%s", self.worker_id)
                        instance_error.append(error)
                        stop_event.set()
                        fence_active()
                        return
                    if self.gpu_resources is not None:
                        try:
                            self.gpu_resources.refresh()
                        except Exception:
                            # GPU telemetry failure must not silently end the
                            # Worker heartbeat. The next cycle retries; stale
                            # sampled_at remains visible through runtime truth.
                            continue

            renewal = threading.Thread(target=renew_instance, name="worker-instance-lease", daemon=True)
            renewal.start()
        try:
            last_busy_log = float('-inf')
            busy_count = 0
            while not stop_event.is_set():
                try:
                    did_work = self.run_once()
                    busy_count = 0
                    if not did_work:
                        stop_event.wait(self.poll_seconds)
                except sqlite3.OperationalError as error:
                    if not is_sqlite_busy(error):
                        raise
                    busy_count += 1
                    if time.monotonic() - last_busy_log >= 30:
                        logger.warning("worker scheduler SQLite busy worker=%s; claim deferred", self.worker_id, exc_info=True)
                        last_busy_log = time.monotonic()
                    stop_event.wait(random.uniform(.1, min(2.0, .25 * 2**min(busy_count, 3))))
            if instance_error and not is_sqlite_busy(instance_error[0]):
                raise instance_error[0]
        finally:
            fence_active()
            renewal_stop.set()
            self._maintenance_wake.set()
            if maintenance_thread is not None:
                maintenance_thread.join(timeout=1.0)
            if renewal is not None:
                renewal.join(timeout=max(1.0, self.worker_instance.lease_seconds / 3 + 0.5))
            if self.worker_instance is not None:
                try:
                    self.worker_instance.release()
                except sqlite3.OperationalError as error:
                    if not is_sqlite_busy(error):
                        raise
                    logger.warning("worker instance release unconfirmed worker=%s", self.worker_id)
