"""Real double-connection proof that the Test reservation commits with the Task.

No fake usage object is involved: the reservation runs on the TaskRepository
connection through ``pre_admit``, and isolation is observed from a second SQLite
connection while the first transaction is still open.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from platform_core.task_runtime import TaskKind, TaskRecord, TaskRepository
from platform_core.training_material_usage import TrainingMaterialUsage

SNAPSHOT = {
    "snapshot_id": "evaluation_atomic",
    "images": [{"image_id": "m1", "role": "test", "content_sha256": "a" * 64,
                "annotation_hash": "b" * 64}],
}


def _counts(path) -> tuple[int, int]:
    with closing(sqlite3.connect(str(path))) as connection:
        tasks = connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        try:
            usage = connection.execute(
                "SELECT COUNT(*) FROM training_material_usage WHERE role='test'").fetchone()[0]
        except sqlite3.OperationalError:
            usage = 0
    return int(tasks), int(usage)


def _repository(tmp_path) -> TaskRepository:
    repository = TaskRepository(tmp_path / "tasks.sqlite3")
    return repository


def _task(task_id: str) -> TaskRecord:
    return TaskRecord.new(task_id, "p", TaskKind.MODEL_EVALUATION, "payload.json", "model.evaluation")


def test_the_test_reservation_is_invisible_until_the_task_transaction_commits(tmp_path):
    repository = _repository(tmp_path)
    usage = TrainingMaterialUsage(repository.path)
    usage.ensure_schema_ready()
    seen = {}

    def admit(connection):
        # Inside the open transaction: a second connection must see nothing yet.
        seen["inside"] = _counts(repository.path)
        usage.record_selected_in(connection, "p", "a", "task-atomic", SNAPSHOT,
                                 enforce_isolation=True, ensure_schema=False)

    repository.create(_task("task-atomic"), pre_admit=admit)
    assert seen["inside"] == (0, 0), "the task must not be visible before COMMIT"
    assert _counts(repository.path) == (1, 1)


def test_a_role_conflict_rolls_back_both_the_task_and_the_reservation(tmp_path):
    repository = _repository(tmp_path)
    usage = TrainingMaterialUsage(repository.path)
    usage.ensure_schema_ready()
    # A live training claim on the same material, in another Task.
    repository.create(TaskRecord.new("train-1", "p", TaskKind.TRAINING, "payload.json", "training"))
    usage.record_selected("p", "a", "train-1", {**SNAPSHOT, "images": [
        {**SNAPSHOT["images"][0], "role": "train"}]}, enforce_isolation=True)

    def admit(connection):
        usage.record_selected_in(connection, "p", "a", "task-atomic", SNAPSHOT,
                                 enforce_isolation=True, ensure_schema=False)

    with pytest.raises(ValueError):
        repository.create(_task("task-atomic"), pre_admit=admit)
    assert repository.get("task-atomic") is None
    tasks, usage_rows = _counts(repository.path)
    assert tasks == 1, "the conflicting evaluation task must not exist"
    assert usage_rows == 0, "no test reservation may survive the rollback"


def test_the_original_create_contract_is_unchanged_without_pre_admit(tmp_path):
    repository = _repository(tmp_path)
    created = repository.create(_task("task-plain"))
    assert created.task_id == "task-plain" and repository.get("task-plain") is not None
    tasks, usage_rows = _counts(repository.path)
    assert (tasks, usage_rows) == (1, 0)
