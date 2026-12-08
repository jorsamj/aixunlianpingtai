from pathlib import Path

import pytest

from platform_core import external_weight_tasks
from platform_core.task_runtime import (
    ArtifactStore,
    Scheduler,
    TaskKind,
    TaskRecord,
    TaskRepository,
    TaskStatus,
)
from platform_core.worker_registry import resolve_worker_registration


class _Artifacts:
    def __init__(self, data_dir: Path):
        self.store = ArtifactStore(data_dir / "artifacts")

    def read_json(self, task_id, ref, default=None):
        return self.store.read_json(task_id, ref, default=default)

    def atomic_write_json(self, task_id, ref, value):
        self.store.atomic_write_json(task_id, ref, value)


class _Repository:
    def heartbeat(self, *_args, **_kwargs):
        pass


class _Context:
    def __init__(self, data_dir: Path, *, task_id="t1", request=None, cancelled=False):
        self.task = type("T", (), {"task_id": task_id, "payload_ref": "request.json"})()
        self.lease = type("L", (), {"lease_token": "lease"})()
        self.artifacts = _Artifacts(data_dir)
        self.repository = _Repository()
        self._cancelled = cancelled
        self.checkpoint = {}
        self.artifacts.atomic_write_json(task_id, "request.json", request or {"project_id": "p", "limit": 1})

    def cancel_requested(self):
        return self._cancelled

    def save_checkpoint(self, payload):
        self.checkpoint = dict(payload)

    def load_checkpoint(self):
        return dict(self.checkpoint) or None


class _FakeService:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []
        self.recorded = []

    def download_pending_weights(self, **_kwargs):
        self.calls.append(_kwargs)
        return self.results.pop(0) if self.results else self._empty()

    def record_weight_download_result(self, project_id, result, **_kwargs):
        self.recorded.append((project_id, dict(result)))

    @staticmethod
    def _empty():
        return {"attempted": 0, "downloaded": 0, "failed": 0, "skipped": 0,
                "remaining": 0, "storage_failed": 0, "storage_unconfigured": 0,
                "unclassified": 0}


def _batch(**overrides):
    base = {"attempted": 1, "downloaded": 1, "failed": 0, "skipped": 0,
            "remaining": 0, "storage_failed": 0, "storage_unconfigured": 0,
            "unclassified": 0, "storage_retried": 0, "storage_uploaded": 0}
    base.update(overrides)
    return base


def _install(monkeypatch, service):
    monkeypatch.setattr(
        external_weight_tasks.ExternalWeightDownloadHandler, "_service", lambda self: service,
    )
    return service


def test_external_weight_download_worker_registration(tmp_path: Path):
    registration = resolve_worker_registration(tmp_path, {"external-weights"})
    assert TaskKind.EXTERNAL_WEIGHT_DOWNLOAD in registration.handlers
    assert "external.weight.download" in registration.capabilities
    assert registration.handlers[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD].data_dir == tmp_path.resolve()


def test_handler_returns_scheduler_tuple_and_writes_result(tmp_path, monkeypatch):
    service = _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path)
    outcome = handler.run(context)
    assert isinstance(outcome, tuple) and outcome[0] == TaskStatus.SUCCEEDED
    assert outcome[1] == external_weight_tasks.RESULT_REF
    result = context.artifacts.read_json("t1", external_weight_tasks.RESULT_REF)
    assert result["terminal_status"] == TaskStatus.SUCCEEDED.value
    assert result["counts"]["downloaded"] == 1
    assert context.checkpoint["stage"] == "committed"
    assert service.recorded and service.recorded[0][0] == "p"


def test_handler_reports_partial_when_remaining_budget_is_left(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch(remaining=7)]))
    outcome = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path).run(_Context(tmp_path))
    assert outcome[0] == TaskStatus.PARTIAL_SUCCESS
    assert "仍有 7 个权重待处理" in (outcome[2] or "")


def test_handler_never_calls_an_oss_failure_a_complete_success(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch(storage_failed=2, storage_unconfigured=1)]))
    context = _Context(tmp_path)
    outcome = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path).run(context)
    assert outcome[0] == TaskStatus.PARTIAL_SUCCESS
    assert "OSS 归档失败" in (outcome[2] or "")
    assert "尚未配置 OSS" in (outcome[2] or "")
    result = context.artifacts.read_json("t1", external_weight_tasks.RESULT_REF)
    assert result["counts"]["storage_failed"] == 2


def test_recover_returns_the_committed_result_without_downloading_again(tmp_path, monkeypatch):
    service = _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path)
    handler.run(context)
    service.calls.clear()
    outcome = handler.recover(context)
    assert outcome[0] == TaskStatus.SUCCEEDED
    assert outcome[1] == external_weight_tasks.RESULT_REF
    assert service.calls == []


def test_recover_rejects_evidence_of_another_task(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path)
    context.checkpoint = {"stage": "committed", "task_id": "another-task", "project_id": "p"}
    with pytest.raises(ValueError, match="another task"):
        handler.recover(context)


def test_recover_rejects_evidence_of_another_project(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path)
    context.checkpoint = {"stage": "committed", "task_id": "t1", "project_id": "other"}
    with pytest.raises(ValueError, match="another project"):
        handler.recover(context)


def test_real_scheduler_finishes_the_download_task(tmp_path, monkeypatch):
    """The real Scheduler path must publish the handler's terminal state."""
    service = _install(monkeypatch, _FakeService([_batch()]))
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    task = TaskRecord.new(
        "extweights-1", "p", TaskKind.EXTERNAL_WEIGHT_DOWNLOAD,
        "request.json", "external.weight.download", 4,
        ("external.weight.download",),
    )
    repository.create(task)
    artifacts.atomic_write_json("extweights-1", "request.json", {"project_id": "p", "limit": 5})
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    scheduler = Scheduler(
        repository, artifacts, "worker-1",
        {TaskKind.EXTERNAL_WEIGHT_DOWNLOAD: handler},
        {"external.weight.download"},
    )
    assert scheduler.run_once() is True
    finished = repository.get("extweights-1")
    assert finished.status is TaskStatus.SUCCEEDED
    assert finished.result_ref == external_weight_tasks.RESULT_REF
    stored = artifacts.read_json("extweights-1", external_weight_tasks.RESULT_REF)
    assert stored["task_id"] == "extweights-1"
    assert stored["counts"]["downloaded"] == 1
    assert service.recorded


def test_real_scheduler_publishes_partial_success_with_reason(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch(failed=1, remaining=3)]))
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    repository.create(TaskRecord.new(
        "extweights-2", "p", TaskKind.EXTERNAL_WEIGHT_DOWNLOAD,
        "request.json", "external.weight.download", 4,
        ("external.weight.download",),
    ))
    artifacts.atomic_write_json("extweights-2", "request.json", {"project_id": "p", "limit": 5})
    scheduler = Scheduler(
        repository, artifacts, "worker-1",
        {TaskKind.EXTERNAL_WEIGHT_DOWNLOAD: external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)},
        {"external.weight.download"},
    )
    assert scheduler.run_once() is True
    finished = repository.get("extweights-2")
    assert finished.status is TaskStatus.PARTIAL_SUCCESS
    assert finished.error and "下载失败" in finished.error


def test_cancelled_task_is_interrupted_not_reported_done(tmp_path, monkeypatch):
    service = _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path, cancelled=True)
    with pytest.raises(InterruptedError):
        handler.run(context)
    assert service.calls == []


def test_recover_rejects_a_forged_or_corrupt_result(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path)
    handler.run(context)
    committed = context.artifacts.read_json("t1", external_weight_tasks.RESULT_REF)

    forged = dict(committed, terminal_status="FAILED")
    context.artifacts.atomic_write_json("t1", external_weight_tasks.RESULT_REF, forged)
    with pytest.raises(ValueError, match="terminal status"):
        handler.recover(context)

    tampered = dict(committed)
    tampered["counts"] = dict(committed["counts"], downloaded=99)
    context.artifacts.atomic_write_json("t1", external_weight_tasks.RESULT_REF, tampered)
    with pytest.raises(ValueError, match="digest"):
        handler.recover(context)

    foreign = dict(committed, project_id="another-project")
    context.artifacts.atomic_write_json("t1", external_weight_tasks.RESULT_REF, foreign)
    with pytest.raises(ValueError, match="another project"):
        handler.recover(context)


def test_recover_rejects_a_result_from_another_request_document(tmp_path, monkeypatch):
    _install(monkeypatch, _FakeService([_batch()]))
    handler = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path)
    context = _Context(tmp_path)
    handler.run(context)
    committed = context.artifacts.read_json("t1", external_weight_tasks.RESULT_REF)
    context.artifacts.atomic_write_json(
        "t1", external_weight_tasks.RESULT_REF, dict(committed, request_ref="other.json"),
    )
    with pytest.raises(ValueError, match="request document"):
        handler.recover(context)
