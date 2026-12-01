import logging
import time
import sqlite3
from types import SimpleNamespace

from platform_core.task_runtime import (
    ArtifactStore,
    Scheduler,
    TaskKind,
    TaskRecord,
    TaskRepository,
    TaskStatus,
)
from platform_core.task_runtime.process_control import ProcessIdentity
from platform_core.task_runtime.worker import WorkerContext


class RecordingHandler:
    def __init__(self):
        self.calls = []

    def run(self, context):
        self.calls.append(("run", context.task.task_id))
        context.save_checkpoint({"committed": 4})
        context.artifacts.atomic_write_json(
            context.task.task_id,
            "result.json",
            {"committed": 4},
        )
        return TaskStatus.SUCCEEDED, "result.json"

    def recover(self, context):
        self.calls.append(("recover", context.load_checkpoint()["committed"]))
        return TaskStatus.SUCCEEDED, "result.json"


def test_scheduler_claims_without_api_request_and_finishes(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    task = TaskRecord.new(
        "video-1",
        "project-1",
        TaskKind.VIDEO_FRAMES,
        "payload.json",
        "cpu:video",
        4,
        ("opencv",),
    )
    repository.create(task)
    artifacts.atomic_write_json("video-1", "payload.json", {"video": "inputs/a.mp4"})
    handler = RecordingHandler()
    scheduler = Scheduler(
        repository,
        artifacts,
        "worker-1",
        {TaskKind.VIDEO_FRAMES: handler},
        {"opencv"},
    )

    assert scheduler.run_once() is True
    assert repository.get("video-1").status is TaskStatus.SUCCEEDED
    assert handler.calls == [("run", "video-1")]


def test_expired_attempt_uses_recover(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(
        TaskRecord.new(
            "video-2",
            "project-1",
            TaskKind.VIDEO_FRAMES,
            "payload.json",
            "cpu:video",
        )
    )
    artifacts.atomic_write_json(
        "video-2",
        "checkpoints/worker.json",
        {"committed": 9},
    )
    assert repository.claim_next("dead", [TaskKind.VIDEO_FRAMES], set(), 1) is not None
    repository.release_expired("2999-01-01T00:00:00+00:00")

    handler = RecordingHandler()
    scheduler = Scheduler(
        repository,
        artifacts,
        "worker-2",
        {TaskKind.VIDEO_FRAMES: handler},
        set(),
    )
    assert scheduler.run_once() is True
    assert handler.calls == [("recover", 9)]


def test_scheduler_turns_cancel_request_into_cancelled(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(
        TaskRecord.new(
            "video-3",
            "project-1",
            TaskKind.VIDEO_FRAMES,
            "payload.json",
            "cpu:video",
        )
    )

    class CancellingHandler(RecordingHandler):
        def run(self, context):
            context.repository.request_cancel(context.task.task_id)
            return TaskStatus.SUCCEEDED, "must-not-be-kept.json"

    scheduler = Scheduler(
        repository,
        artifacts,
        "worker-3",
        {TaskKind.VIDEO_FRAMES: CancellingHandler()},
        set(),
    )
    scheduler.run_once()
    task = repository.get("video-3")
    assert task.status is TaskStatus.CANCELLED
    assert task.result_ref is None


def test_cancel_interrupt_does_not_become_failed(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(
        TaskRecord.new(
            "video-4",
            "project-1",
            TaskKind.VIDEO_FRAMES,
            "payload.json",
            "cpu:video",
        )
    )

    class InterruptedHandler(RecordingHandler):
        def run(self, context):
            context.repository.request_cancel(context.task.task_id)
            raise InterruptedError("cancelled at frame boundary")

    Scheduler(
        repository,
        artifacts,
        "worker-4",
        {TaskKind.VIDEO_FRAMES: InterruptedHandler()},
        set(),
    ).run_once()
    task = repository.get("video-4")
    assert task.status is TaskStatus.CANCELLED
    assert task.error is None


def test_cancelled_training_releases_reservation_and_next_task_is_claimed(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    for task_id in ("train-a", "train-b"):
        repository.create(
            TaskRecord.new(
                task_id,
                "project-1",
                TaskKind.TRAINING,
                "payload.json",
                "training:auto",
                required_capabilities=("training.ultralytics",),
            )
        )
        artifacts.atomic_write_json(task_id, "payload.json", {})

    class ReservationGPU:
        def refresh(self):
            return None

        def admit(self, database, task, worker_id, token, expires_at, now):
            database.execute(
                """
                INSERT INTO gpu_reservations(
                    task_id,gpu_uuid,gpu_index,reserved_bytes,estimated_bytes,
                    worker_id,worker_slot,lease_token,policy,share_eligible,
                    created_at,heartbeat_at,expires_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    task["task_id"], "GPU-test", 0, 1, 1, worker_id, "slot-one",
                    token, "exclusive", 0, now, now, expires_at,
                ),
            )
            return True, None

        def assignment(self, lease):
            return {
                "requested_device": "auto",
                "assigned_device": "cuda:0",
                "gpu_uuid": "GPU-test",
                "gpu_index": 0,
                "worker_id": lease.worker_id,
                "lease_token": lease.lease_token,
            }

    calls = []

    class TrainingHandler(RecordingHandler):
        def run(self, context):
            calls.append(context.task.task_id)
            if context.task.task_id == "train-a":
                context.repository.request_cancel(context.task.task_id)
                raise RuntimeError("terminated child exited with code -15")
            return TaskStatus.SUCCEEDED, "result.json"

    scheduler = Scheduler(
        repository,
        artifacts,
        "training-worker",
        {TaskKind.TRAINING: TrainingHandler()},
        {"training.ultralytics"},
        gpu_resources=ReservationGPU(),
    )

    assert scheduler.run_once() is True
    cancelled = repository.get("train-a")
    assert cancelled.status is TaskStatus.CANCELLED
    assert cancelled.worker_id is None
    assert cancelled.lease_expires_at is None
    with repository._connect() as database:
        assert database.execute(
            "SELECT COUNT(*) FROM gpu_reservations WHERE task_id='train-a'"
        ).fetchone()[0] == 0

    assert scheduler.run_once() is True
    assert repository.get("train-b").status is TaskStatus.SUCCEEDED
    assert calls == ["train-a", "train-b"]


def test_cancel_does_not_release_gpu_when_bound_process_cleanup_is_unverified(tmp_path, monkeypatch):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(
        TaskRecord.new(
            "train-unsafe-cleanup",
            "project-1",
            TaskKind.TRAINING,
            "payload.json",
            "training:auto",
            required_capabilities=("training.ultralytics",),
        )
    )
    artifacts.atomic_write_json("train-unsafe-cleanup", "payload.json", {})

    class ReservationGPU:
        def refresh(self):
            return None

        def admit(self, database, task, worker_id, token, expires_at, now):
            database.execute(
                """
                INSERT INTO gpu_reservations(
                    task_id,gpu_uuid,gpu_index,reserved_bytes,estimated_bytes,
                    worker_id,worker_slot,lease_token,policy,share_eligible,
                    created_at,heartbeat_at,expires_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    task["task_id"], "GPU-test", 0, 1, 1, worker_id, "slot-one",
                    token, "exclusive", 0, now, now, expires_at,
                ),
            )
            return True, None

        def assignment(self, lease):
            return {
                "requested_device": "auto",
                "assigned_device": "cuda:0",
                "gpu_uuid": "GPU-test",
                "gpu_index": 0,
                "worker_id": lease.worker_id,
                "lease_token": lease.lease_token,
            }

    class CancellingHandler(RecordingHandler):
        def run(self, context):
            context.bind_process(ProcessIdentity(12345, 1.0, "command-hash"))
            context.repository.request_cancel(context.task.task_id)
            raise RuntimeError("cleanup could not be verified")

    monkeypatch.setattr(WorkerContext, "terminate_bound_process", lambda self, timeout=5.0: False)
    scheduler = Scheduler(
        repository,
        artifacts,
        "training-worker",
        {TaskKind.TRAINING: CancellingHandler()},
        {"training.ultralytics"},
        gpu_resources=ReservationGPU(),
    )

    assert scheduler.run_once() is True
    held = repository.get("train-unsafe-cleanup")
    assert held.status is TaskStatus.CANCEL_REQUESTED
    assert held.lease_expires_at is not None
    with repository._connect() as database:
        assert database.execute(
            "SELECT COUNT(*) FROM gpu_reservations WHERE task_id='train-unsafe-cleanup'"
        ).fetchone()[0] == 1


def test_failed_task_releases_resource_before_next_scheduler_claim(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    for task_id in ("first", "next"):
        repository.create(
            TaskRecord.new(task_id, "project-1", TaskKind.VIDEO_FRAMES, "payload.json", "cpu:video")
        )

    calls = []

    class FailThenSucceed(RecordingHandler):
        def run(self, context):
            calls.append(context.task.task_id)
            if context.task.task_id == "first":
                raise RuntimeError("expected failure")
            return TaskStatus.SUCCEEDED, "result.json"

    scheduler = Scheduler(
        repository,
        artifacts,
        "worker",
        {TaskKind.VIDEO_FRAMES: FailThenSucceed()},
        set(),
    )

    assert scheduler.run_once() is True
    assert repository.get("first").status is TaskStatus.FAILED
    assert scheduler.run_once() is True
    assert repository.get("next").status is TaskStatus.SUCCEEDED
    assert calls == ["first", "next"]


def test_transient_sqlite_busy_leaves_task_recoverable(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(TaskRecord.new(
        "sqlite-busy",
        "project-1",
        TaskKind.VIDEO_FRAMES,
        "payload.json",
        "cpu:video",
    ))

    class BusyThenRecover:
        def run(self, _context):
            raise sqlite3.OperationalError("database is locked")

        def recover(self, _context):
            return TaskStatus.SUCCEEDED, "result.json"

    scheduler = Scheduler(
        repository,
        artifacts,
        "worker-sqlite",
        {TaskKind.VIDEO_FRAMES: BusyThenRecover()},
        set(),
    )
    assert scheduler.run_once() is True
    uncertain = repository.get("sqlite-busy")
    assert uncertain is not None and uncertain.status is TaskStatus.RUNNING
    assert uncertain.error is None
    assert repository.release_expired("2999-01-01T00:00:00+00:00") == 1
    assert scheduler.run_once() is True
    assert repository.get("sqlite-busy").status is TaskStatus.SUCCEEDED


def test_lease_renewal_failure_logs_non_secret_diagnostics(tmp_path, caplog):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    scheduler = Scheduler(repository, ArtifactStore(tmp_path / "artifacts"), "worker-a800", {}, set())

    class StopAfterOneCycle:
        def wait(self, _seconds):
            return False

    context = SimpleNamespace(
        task=SimpleNamespace(task_id="trainprep-1", kind=TaskKind.TRAINING_PREPARE),
        execution_generation=2,
        diagnostic_stage="materializing_sources",
        heartbeat=lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")),
        mark_lease_lost=lambda: None,
        terminate_bound_process=lambda: True,
    )
    with caplog.at_level(logging.ERROR, logger="platform_core.task_runtime.scheduler"):
        scheduler._renew_lease(context, StopAfterOneCycle())

    message = "\n".join(record.getMessage() for record in caplog.records)
    assert "trainprep-1" in message
    assert "TRAINING_PREPARE" in message
    assert "worker-a800" in message
    assert "generation=2" in message
    assert "materializing_sources" in message
    assert "database_unavailable" in message
    assert "OperationalError" in message
    assert "database is locked" in message
    assert "lease_token" not in message


def test_scheduler_claim_recovery_capability_and_empty_handlers(tmp_path, monkeypatch):
    from platform_core.task_node_assignments import AssignmentAwareFencedTaskRepository
    from platform_core.task_runtime.fenced_repository import FencedTaskRepository
    for cls in (TaskRepository, FencedTaskRepository, AssignmentAwareFencedTaskRepository):
        for empty in (False, True):
            repo = cls(tmp_path / f'{cls.__name__}-{empty}.sqlite3')
            repo.create(TaskRecord.new('expired', 'p', TaskKind.DEPLOYMENT_TEST, 'payload.json', 'cpu:test'))
            lease = repo.claim_next('old', [TaskKind.DEPLOYMENT_TEST], set())
            assert lease is not None
            with repo._connect() as db:
                db.execute("UPDATE tasks SET lease_expires_at='2000-01-01T00:00:00+00:00' WHERE task_id='expired'")
            calls = []
            original = repo.release_expired
            def release(*a, **kw):
                calls.append('release')
                return original(*a, **kw)
            monkeypatch.setattr(repo, 'release_expired', release)
            if hasattr(repo, 'reap_expired_processes'):
                reaper = repo.reap_expired_processes
                def reap(*a, **kw):
                    calls.append('reap')
                    return reaper(*a, **kw)
                monkeypatch.setattr(repo, 'reap_expired_processes', reap)
            scheduler = Scheduler(repo, ArtifactStore(tmp_path / 'artifacts'), 'new',
                                  {} if empty else {TaskKind.VIDEO_FRAMES: RecordingHandler()}, set())
            assert scheduler.run_once() is False  # No matching queued candidate.
            assert calls.count('release') == int(empty)
            if hasattr(repo, 'reap_expired_processes'):
                assert calls[0] == 'reap'
            assert repo.get('expired').status is TaskStatus.QUEUED
            handler = SimpleNamespace(run=lambda c: (TaskStatus.SUCCEEDED, None),
                                      recover=lambda c: (TaskStatus.SUCCEEDED, None))
            scheduler.handlers = {TaskKind.DEPLOYMENT_TEST: handler}
            assert scheduler.run_once() is True
            assert repo.get('expired').status is TaskStatus.SUCCEEDED
            assert repo.get('expired').attempt == 2
            assert calls.count('release') == int(empty)


def test_scheduler_legacy_repository_keeps_outer_recovery(tmp_path):
    calls = []
    repo = SimpleNamespace(reap_expired_processes=lambda: calls.append('reap'),
                           release_expired=lambda: calls.append('release'),
                           claim_next=lambda *a, **kw: calls.append('claim'))
    scheduler = Scheduler(repo, ArtifactStore(tmp_path / 'artifacts'), 'legacy',
                          {TaskKind.VIDEO_FRAMES: RecordingHandler()}, set())
    assert scheduler.run_once() is False
    assert calls == ['reap', 'release', 'claim']

class SlowRenewingHandler:
    def __init__(self, delay: float):
        self.delay = delay

    def run(self, context):
        time.sleep(self.delay)
        context.artifacts.atomic_write_json(
            context.task.task_id, "result.json", {"slept": self.delay},
        )
        return TaskStatus.SUCCEEDED, "result.json"

    def recover(self, context):
        return TaskStatus.SUCCEEDED, "result.json"


def test_scheduler_renews_lease_across_the_initial_window(tmp_path):
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(TaskRecord.new(
        "slow-1", "project-1", TaskKind.VIDEO_FRAMES, "payload.json",
        "cpu:video", 4, ("opencv",),
    ))
    artifacts.atomic_write_json("slow-1", "payload.json", {"video": "inputs/a.mp4"})
    scheduler = Scheduler(
        repository, artifacts, "worker-1",
        {TaskKind.VIDEO_FRAMES: SlowRenewingHandler(4.0)}, {"opencv"},
        lease_seconds=3,
    )
    started = time.monotonic()
    assert scheduler.run_once() is True
    assert repository.get("slow-1").status is TaskStatus.SUCCEEDED
    assert time.monotonic() - started >= 3.5
