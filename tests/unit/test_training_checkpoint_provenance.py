"""Checkpoint provenance: recorded save identity, phase truth and attempt isolation.

The formal report may only claim the epoch that really produced the archived
weights. A historical highest metric, a stopping epoch and the actually saved
checkpoint are three different facts, and a retried attempt may never inherit
the previous attempt's best identity.
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest

from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus
from platform_core.task_runtime.artifacts import ArtifactStore
from platform_core.training_metrics import (
    TrainingMetrics,
    checkpoint_binding,
    read_metrics,
)
from platform_core.training_reader_views import report_display


class _Dataset:
    def __len__(self):
        return 4


class _Loader:
    def __init__(self):
        self.dataset = _Dataset()
        self.batch_size = 1


class _Trainer:
    """Minimal trainer surface; ``save_model`` really rewrites best.pt."""

    def __init__(self, epoch=0, total=2, best_path=None, fitness=None, stopper=None,
                 metrics=None, last_path=None):
        self.epoch = epoch
        self.epochs = total
        self.train_loader = _Loader()
        self.metrics = metrics if metrics is not None else {"metrics/mAP50(B)": 0.5}
        self.best = best_path
        self.last = last_path
        self.fitness = fitness
        if stopper is not None:
            self.stopper = stopper
        self.saved = []

    def save_model(self):
        self.best.write_bytes(f"epoch-{int(self.epoch) + 1}".encode())
        if self.last is not None:
            self.last.write_bytes(f"last-epoch-{int(self.epoch) + 1}".encode())
        self.saved.append(int(self.epoch) + 1)
        return True


class _UnchangedSaveTrainer(_Trainer):
    def save_model(self):
        return True


class _FailingSaveTrainer(_Trainer):
    def save_model(self):
        raise RuntimeError("best.pt write failed")


def _stopper(best_epoch, best_fitness):
    return SimpleNamespace(best_epoch=best_epoch, best_fitness=best_fitness)


def _recorder(tmp_path, attempt=1):
    return TrainingMetrics(
        tmp_path / "training-metrics.sqlite3", {"resolved_batch": 1}, attempt=attempt,
    )


def _summary(recorder):
    return read_metrics(recorder.path)


def _weights(tmp_path, name="best.pt", payload=b"weights-v1"):
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def test_the_saved_checkpoints_own_fitness_beats_the_stopping_fitness(tmp_path):
    best = _weights(tmp_path)
    trainer = _Trainer(
        epoch=2, total=3, best_path=best, fitness=0.6,
        stopper=_stopper(2, 0.55),
    )
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)

    summary = _summary(recorder)
    # EarlyStopping keeps the earlier improving epoch ...
    assert summary["best_epoch"] == 2
    # ... while Ultralytics re-saved best.pt on a positive-fitness tie.
    assert summary["best_checkpoint_epoch"] == 3
    assert summary["best_checkpoint_phase"] == "training"
    # The archived model's own fitness, not the stopper's stored value.
    assert summary["best_checkpoint_fitness"] == 0.6
    history = summary["checkpoint_history"]
    assert [(row["epoch"], row["accepted_as_best"]) for row in history] == [(3, True)]

    binding = checkpoint_binding(best, summary)
    assert binding["identity"] == "recorded_save"
    assert binding["evidence"] == "checkpoint_history"
    assert binding["checkpoint_epoch"] == 3
    assert binding["checkpoint_fitness"] == 0.6


def test_last_pt_records_its_own_save_epoch_not_the_best_epoch(tmp_path):
    best = _weights(tmp_path, "best.pt")
    last = _weights(tmp_path, "last.pt")
    trainer = _Trainer(
        epoch=4, total=6, best_path=best, last_path=last, fitness=0.4,
        stopper=_stopper(3, 0.7),
    )
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)

    summary = _summary(recorder)
    assert summary["last_checkpoint_epoch"] == 5
    assert summary["last_checkpoint_phase"] == "training"
    assert summary["last_checkpoint_fitness"] == 0.4
    assert [(row["epoch"], row["last_path"]) for row in summary["last_checkpoint_history"]] == [
        (5, str(last)),
    ]
    binding = checkpoint_binding(last, summary, role="last")
    assert binding["identity"] == "recorded_save"
    assert binding["evidence"] == "last_checkpoint_history"
    assert binding["checkpoint_epoch"] == 5
    assert binding["checkpoint_fitness"] == 0.4
    # The best file retained its own recorded epoch (best did not change here).
    best_binding = checkpoint_binding(best, summary)
    assert best_binding["checkpoint_epoch"] == 5


def test_a_weaker_continuation_keeps_its_own_checkpoint_but_not_the_best_identity(tmp_path):
    base_best = _weights(tmp_path, "base-best.pt")
    recorder = _recorder(tmp_path)
    base = _Trainer(epoch=4, total=5, best_path=base_best, fitness=0.8,
                    stopper=_stopper(5, 0.8))
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    base.save_model()
    recorder.on_epoch_end(base)

    cont_best = _weights(tmp_path, "cont-best.pt")
    continuation = _Trainer(epoch=0, total=2, best_path=cont_best, fitness=0.65,
                            stopper=_stopper(1, 0.65))
    recorder.bind_trainer(continuation, epoch_offset=5, phase="ai_continuation")
    continuation.save_model()
    recorder.on_epoch_end(continuation, epoch_offset=5, phase="ai_continuation")

    summary = _summary(recorder)
    # The stronger base phase keeps the published best identity ...
    assert summary["best_checkpoint_epoch"] == 5
    assert summary["best_checkpoint_phase"] == "training"
    assert summary["best_epoch"] == 5
    # ... and the in-memory identity agrees with SQLite after the refusal.
    assert recorder.best_checkpoint_epoch == 5
    assert recorder.best_checkpoint_phase == "training"
    # Each phase still keeps its own real save.
    rows = summary["checkpoint_history"]
    assert [(row["epoch"], row["phase"], row["accepted_as_best"]) for row in rows] == [
        (5, "training", True),
        (6, "ai_continuation", False),
    ]
    cont_binding = checkpoint_binding(cont_best, summary)
    assert (cont_binding["identity"], cont_binding["phase"], cont_binding["checkpoint_epoch"]) == (
        "recorded_save", "ai_continuation", 6,
    )
    base_binding = checkpoint_binding(base_best, summary)
    assert (base_binding["phase"], base_binding["checkpoint_epoch"]) == ("training", 5)


def test_a_stronger_continuation_replaces_the_published_best(tmp_path):
    base_best = _weights(tmp_path, "base-best.pt")
    recorder = _recorder(tmp_path)
    base = _Trainer(epoch=1, total=2, best_path=base_best, fitness=0.3,
                    stopper=_stopper(2, 0.3))
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    base.save_model()
    recorder.on_epoch_end(base)

    cont_best = _weights(tmp_path, "cont-best.pt")
    continuation = _Trainer(epoch=0, total=2, best_path=cont_best, fitness=0.9,
                            stopper=_stopper(1, 0.9))
    recorder.bind_trainer(continuation, epoch_offset=2, phase="ai_continuation")
    continuation.save_model()
    recorder.on_epoch_end(continuation, epoch_offset=2, phase="ai_continuation")

    summary = _summary(recorder)
    assert summary["best_checkpoint_epoch"] == 3
    assert summary["best_checkpoint_phase"] == "ai_continuation"
    assert summary["best_epoch"] == 3
    assert recorder.best_checkpoint_epoch == 3


def test_zero_fitness_is_a_real_measurement_not_a_missing_value(tmp_path):
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.0,
                       stopper=_stopper(1, 0.0))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)

    summary = _summary(recorder)
    assert summary["best_checkpoint_fitness"] == 0.0
    assert summary["best_epoch_fitness"] == 0.0
    assert summary["checkpoint_history"][0]["fitness"] == 0.0


def test_an_unverified_fitness_cannot_displace_a_proven_best(tmp_path):
    base_best = _weights(tmp_path, "base-best.pt")
    recorder = _recorder(tmp_path)
    base = _Trainer(epoch=0, total=1, best_path=base_best, fitness=0.8,
                    stopper=_stopper(1, 0.8))
    recorder.bind_trainer(base)
    base.save_model()
    recorder.on_epoch_end(base)

    cont_best = _weights(tmp_path, "cont-best.pt")
    continuation = _Trainer(epoch=0, total=1, best_path=cont_best, fitness=None,
                            stopper=_stopper(1, None))
    recorder.bind_trainer(continuation, epoch_offset=1, phase="ai_continuation")
    continuation.save_model()
    recorder.on_epoch_end(continuation, epoch_offset=1, phase="ai_continuation")

    summary = _summary(recorder)
    assert summary["best_checkpoint_epoch"] == 1
    assert summary["best_checkpoint_fitness"] == 0.8
    assert summary["best_epoch"] == 1
    assert summary["best_epoch_fitness"] == 0.8
    refused = summary["checkpoint_history"][-1]
    assert refused["accepted_as_best"] is False and refused["fitness"] is None


def test_a_failed_checkpoint_save_records_no_evidence(tmp_path):
    best = _weights(tmp_path)
    trainer = _FailingSaveTrainer(epoch=0, total=1, best_path=best, fitness=0.7,
                                  stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    with pytest.raises(RuntimeError):
        trainer.save_model()
    summary = _summary(recorder)
    assert "checkpoint_history" not in summary
    assert "best_checkpoint_epoch" not in summary


def test_a_save_that_did_not_rewrite_best_records_no_evidence(tmp_path):
    best = _weights(tmp_path)
    trainer = _UnchangedSaveTrainer(epoch=0, total=1, best_path=best, fitness=0.7,
                                    stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    summary = _summary(recorder)
    assert "checkpoint_history" not in summary
    assert "best_checkpoint_epoch" not in summary


def test_an_archived_file_that_moved_after_the_save_cannot_claim_the_epoch(tmp_path):
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.7,
                       stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    summary = _summary(recorder)
    assert checkpoint_binding(best, summary)["identity"] == "recorded_save"

    stat = best.stat()
    os.utime(best, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    moved = checkpoint_binding(best, summary)
    assert moved["identity"] == "stamp_mismatch"
    assert moved["checkpoint_epoch"] is None

    other = _weights(tmp_path, "other-best.pt")
    unrecorded = checkpoint_binding(other, summary)
    assert unrecorded["identity"] == "unrecorded"
    assert unrecorded["checkpoint_epoch"] is None


def test_each_phase_keeps_its_own_final_validation(tmp_path):
    base_best = _weights(tmp_path, "base-best.pt")
    cont_best = _weights(tmp_path, "cont-best.pt")
    recorder = _recorder(tmp_path)
    base = _Trainer(epoch=0, total=1, best_path=base_best, fitness=0.6,
                    stopper=_stopper(1, 0.6))
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    recorder.record_final_validation(base)
    continuation = _Trainer(epoch=0, total=1, best_path=cont_best, fitness=0.5,
                            stopper=_stopper(1, 0.5))
    recorder.bind_trainer(continuation, epoch_offset=1, phase="ai_continuation")
    recorder.record_final_validation(continuation)

    summary = _summary(recorder)
    phases = [row["phase"] for row in summary["final_validations"]]
    assert phases == ["training", "ai_continuation"]
    # The latest is exposed for compatibility, but the base entry stays intact.
    assert summary["final_validation"]["phase"] == "ai_continuation"
    base_entry = summary["final_validations"][0]
    assert base_entry["checkpoint"]["best_path"] == str(base_best)
    assert base_entry["metrics"] == {"metrics/mAP50(B)": 0.5}
    assert checkpoint_binding(base_best, summary)["identity"] == "final_validation_model"
    assert checkpoint_binding(cont_best, summary)["phase"] == "ai_continuation"


def test_early_stopping_keeps_the_plan_and_the_completed_epochs_apart(tmp_path):
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=1, total=5, best_path=best, fitness=0.4,
                       stopper=_stopper(2, 0.4))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)

    summary = _summary(recorder)
    # Planned 5, actually completed 2: the plan is not rewritten as completed.
    assert summary["latest_epoch"]["epoch"] == 2
    assert summary["latest_epoch"]["total_epochs"] == 5
    assert summary["best_checkpoint_epoch"] == 2
    assert summary["best_epoch"] == 2
    assert all(row["epoch"] <= 2 for row in summary["checkpoint_history"])


def test_a_final_eval_rewritten_best_still_binds_to_its_recorded_epoch(tmp_path):
    """Ultralytics strips the optimizer from best.pt before final validation."""
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.7,
                       stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()  # real save at epoch 1
    recorder.on_epoch_end(trainer)
    saved = _summary(recorder)["checkpoint_history"][-1]

    # final_eval rewrites the file (strip_optimizer) and only then validates it.
    best.write_bytes(b"stripped-by-final-eval")
    recorder.record_final_validation(trainer)
    summary = _summary(recorder)
    final = summary["final_validations"][-1]
    assert final["checkpoint"]["rewritten_by_final_eval"] is True
    assert final["checkpoint"]["checkpoint_epoch"] == 1

    binding = checkpoint_binding(best, summary)
    assert binding["identity"] == "final_validation_model"
    assert binding["evidence"] == "final_validation"
    assert binding["checkpoint_epoch"] == 1
    assert binding["checkpoint_fitness"] == 0.7
    assert binding["rewritten_by_final_eval"] is True
    # The bytes really changed; the epoch comes from the recorded save, not from
    # the rewritten file's own metadata.
    assert (final["checkpoint"]["size_bytes"], final["checkpoint"]["mtime_ns"]) != (
        saved["size_bytes"], saved["mtime_ns"])


def test_each_phase_binds_its_own_rewritten_best_to_its_own_epoch(tmp_path):
    """A weaker continuation archive never borrows the base phase's epoch."""
    base_best = _weights(tmp_path, "base-best.pt")
    recorder = _recorder(tmp_path)
    base = _Trainer(epoch=4, total=5, best_path=base_best, fitness=0.8,
                    stopper=_stopper(5, 0.8))
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    base.save_model()
    recorder.on_epoch_end(base)
    base_best.write_bytes(b"base-stripped-by-final-eval")
    recorder.record_final_validation(base)

    cont_best = _weights(tmp_path, "cont-best.pt")
    continuation = _Trainer(epoch=0, total=2, best_path=cont_best, fitness=0.65,
                            stopper=_stopper(1, 0.65))
    recorder.bind_trainer(continuation, epoch_offset=5, phase="ai_continuation")
    continuation.save_model()
    recorder.on_epoch_end(continuation, epoch_offset=5, phase="ai_continuation")
    cont_best.write_bytes(b"cont-stripped-by-final-eval")
    recorder.record_final_validation(continuation)

    summary = _summary(recorder)
    base_binding = checkpoint_binding(base_best, summary)
    cont_binding = checkpoint_binding(cont_best, summary)
    assert (base_binding["identity"], base_binding["phase"],
            base_binding["checkpoint_epoch"]) == (
        "final_validation_model", "training", 5)
    assert (cont_binding["identity"], cont_binding["phase"],
            cont_binding["checkpoint_epoch"]) == (
        "final_validation_model", "ai_continuation", 6)
    # The stronger base phase keeps the published best identity; the archived
    # continuation file still has its own real save identity.
    assert summary["best_checkpoint_epoch"] == 5
    assert summary["best_checkpoint_phase"] == "training"
    assert recorder.best_checkpoint_epoch == 5


def test_a_runtime_sample_never_erases_checkpoint_or_final_validation_evidence(tmp_path):
    """The background sampler owns telemetry only; evidence must survive it."""
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.7,
                       stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)
    best.write_bytes(b"stripped-by-final-eval")
    recorder.record_final_validation(trainer)
    before = _summary(recorder)
    assert before["final_validation"]["phase"] == "training"

    recorder.sample()  # exactly what the recorder thread does every interval

    after = _summary(recorder)
    assert after["final_validation"] == before["final_validation"]
    assert after["final_validations"] == before["final_validations"]
    assert after["checkpoint_history"] == before["checkpoint_history"]
    assert after["best_checkpoint_epoch"] == before["best_checkpoint_epoch"] == 1
    assert after["best_epoch"] == before["best_epoch"] == 1
    assert after["recorder_capabilities"] == before["recorder_capabilities"]
    assert after["attempt"] == 1
    assert after.get("latest")  # runtime telemetry still updated


def test_evidence_survives_the_recorder_thread_and_close(tmp_path):
    """The real lifecycle starts the sampler thread and closes it after training."""
    import time as _time

    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.7,
                       stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)
    recorder.record_final_validation(trainer)
    recorder.start()
    _time.sleep(0.3)  # the thread samples immediately on start
    recorder.close()

    summary = _summary(recorder)
    assert summary.get("final_validation"), summary.keys()
    assert summary.get("checkpoint_history")
    assert summary.get("best_checkpoint_epoch") == 1


def test_final_validation_is_recorded_without_any_project_callback(tmp_path):
    """The recorder owns this evidence; callback dispatch is not the source of truth."""
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.7,
                       stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)

    def final_eval():
        trainer.epoch += 1  # what BaseTrainer.final_eval does
        trainer.metrics = {"metrics/mAP50(B)": 0.42}

    trainer.final_eval = final_eval
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)
    trainer.final_eval()  # no on_fit_epoch_end callback is registered at all

    summary = _summary(recorder)
    assert summary["final_validation"]["phase"] == "training"
    assert summary["final_validation"]["metrics"] == {"metrics/mAP50(B)": 0.42}
    assert summary["final_validations"][-1]["checkpoint"]["checkpoint_epoch"] == 1
    # The guarded re-entry never becomes a training epoch row.
    history = read_metrics(recorder.path, include_history=True)
    assert [row["epoch"] for row in history["epochs"]] == [1]


def test_a_documented_post_save_rewrite_binds_to_the_recorded_save_only_when_allowed(tmp_path):
    """The hardened finalizer stops the worker after strip_optimizer rewrote best.pt."""
    best = _weights(tmp_path)
    trainer = _Trainer(epoch=0, total=1, best_path=best, fitness=0.7,
                       stopper=_stopper(1, 0.7))
    recorder = _recorder(tmp_path)
    recorder.bind_trainer(trainer)
    trainer.save_model()
    recorder.on_epoch_end(trainer)
    summary = _summary(recorder)
    assert checkpoint_binding(best, summary)["identity"] == "recorded_save"

    best.write_bytes(b"stripped-by-hardened-finalizer")
    strict = checkpoint_binding(best, summary)
    assert strict["identity"] == "stamp_mismatch"
    assert strict["checkpoint_epoch"] is None

    bound = checkpoint_binding(best, summary, allow_post_save_rewrite=True)
    assert bound["identity"] == "post_save_rewrite"
    assert bound["evidence"] == "checkpoint_history"
    assert bound["phase"] == "training"
    assert bound["checkpoint_epoch"] == 1
    assert bound["checkpoint_fitness"] == 0.7
    assert bound["rewritten_after_save"] is True


def test_the_reader_accepts_the_hardened_post_save_rewrite_epoch(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")
    archive = {
        "selection_rule": "final_segment_best_else_last",
        "archived_phase": "training",
        "best": {
            "identity": "post_save_rewrite", "role": "best", "file_name": "best.pt",
            "size_bytes": 4096, "phase": "training", "checkpoint_epoch": 1,
            "checkpoint_fitness": 0.0, "rewritten_after_save": True,
            "evidence": "checkpoint_history",
        },
    }
    report = _report_for_archive(store, archive, current_epoch=1)
    assert report["metric_source"] == "report"
    assert report["best_checkpoint_epoch"] == 1
    assert report["model_binding"]["identity"] == "post_save_rewrite"
    assert report["model_binding"]["best"]["rewritten_after_save"] is True


# --- Attempt isolation ------------------------------------------------------


def _record_attempt_one(recorder, tmp_path):
    best = _weights(tmp_path, "attempt-one-best.pt")
    trainer = _Trainer(epoch=4, total=5, best_path=best, fitness=0.9,
                       stopper=_stopper(5, 0.9))
    recorder.bind_trainer(trainer, epoch_offset=0, phase="training")
    trainer.save_model()
    recorder.on_epoch_end(trainer)
    recorder.record_final_validation(trainer)
    return best


def test_a_retried_attempt_never_inherits_the_previous_attempt_identity(tmp_path):
    first = _recorder(tmp_path, attempt=1)
    _record_attempt_one(first, tmp_path)

    second = _recorder(tmp_path, attempt=2)
    best = _weights(tmp_path, "attempt-two-best.pt")
    weak = _Trainer(epoch=0, total=1, best_path=best, fitness=0.3,
                    stopper=_stopper(1, 0.3))
    second.bind_trainer(weak)
    weak.save_model()
    second.on_epoch_end(weak)
    second.record_final_validation(weak)

    summary = _summary(second)
    assert summary["attempt"] == 2
    # The new attempt owns its own (weaker) identity.
    assert summary["best_epoch"] == 1
    assert summary["best_epoch_fitness"] == 0.3
    assert summary["best_checkpoint_epoch"] == 1
    assert summary["final_validation"]["attempt"] == 2
    assert [row["phase"] for row in summary["final_validations"]] == ["training"]
    # The previous attempt stays readable as history, clearly attributed.
    previous = summary["previous_attempts"][-1]
    assert previous["attempt"] == 1
    assert previous["best_epoch"] == 5
    assert previous["best_checkpoint_fitness"] == 0.9
    assert summary["attempt_isolated_from"] == 1
    # Already-isolated evidence is not moved twice.
    assert len([item for item in summary["previous_attempts"] if item["attempt"] == 1]) == 1


def test_a_retried_attempt_without_a_best_keeps_the_best_unknown(tmp_path):
    first = _recorder(tmp_path, attempt=1)
    _record_attempt_one(first, tmp_path)

    second = _recorder(tmp_path, attempt=2)
    trainer = _Trainer(epoch=0, total=1, fitness=None, stopper=_stopper(0, None))
    second.bind_trainer(trainer)
    second.on_epoch_end(trainer)

    summary = _summary(second)
    assert "best_epoch" not in summary, summary
    assert "best_checkpoint_epoch" not in summary, summary
    assert "final_validation" not in summary, summary
    assert summary.get("previous_attempts", [{}])[-1].get("best_epoch") == 5


def test_a_restarted_worker_of_the_same_attempt_keeps_its_identity(tmp_path):
    first = _recorder(tmp_path, attempt=2)
    best = _weights(tmp_path, "attempt-two-best.pt")
    trainer = _Trainer(epoch=2, total=5, best_path=best, fitness=0.7,
                       stopper=_stopper(3, 0.7))
    first.bind_trainer(trainer)
    trainer.save_model()
    first.on_epoch_end(trainer)

    restarted = _recorder(tmp_path, attempt=2)
    assert _summary(restarted)["best_epoch"] == 3
    weaker = _Trainer(epoch=3, total=5, best_path=best, fitness=0.4,
                      stopper=_stopper(3, 0.4))
    restarted.bind_trainer(weaker)
    weaker.save_model()
    restarted.on_epoch_end(weaker)
    summary = _summary(restarted)
    assert summary["best_epoch"] == 3
    assert summary["best_checkpoint_epoch"] == 3
    assert summary["best_checkpoint_fitness"] == 0.7


# --- Reader binding ---------------------------------------------------------


def _report_for_archive(store, archive, *, best_metrics=None, current_epoch=6):
    store.atomic_write_json("t", "result.json", {
        "training_report": {
            "best_metrics": best_metrics if best_metrics is not None
            else {"metrics/mAP50(B)": 0.72},
            "metrics": {"metrics/mAP50(B)": 0.72},
            "model_archive": archive,
        },
        "best_epoch": 5,
        "completed_epochs": current_epoch,
        "current_epoch": current_epoch,
    })
    task = replace(
        TaskRecord.new("t", "p", TaskKind.TRAINING, "payload.json", "training:auto"),
        status=TaskStatus.SUCCEEDED,
    )
    return report_display("t", task, store, store.root.parent / "missing.json")


def test_the_reader_binds_report_metrics_to_the_archived_checkpoint(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")
    archive = {
        "selection_rule": "final_segment_best_else_last",
        "archived_phase": "ai_continuation",
        "best": {
            "identity": "recorded_save", "role": "best", "file_name": "run_best.pt",
            "size_bytes": 4096, "phase": "ai_continuation", "checkpoint_epoch": 6,
            "checkpoint_fitness": 0.72, "recorded_at": "2026-12-14T00:00:00+00:00",
            "evidence": "checkpoint_history",
        },
        "history_best": {"epoch": 5, "phase": "training", "fitness": 0.8,
                         "basis": "training_history"},
        "phase_checkpoints": [
            {"epoch": 5, "phase": "training", "fitness": 0.8, "accepted_as_best": True},
            {"epoch": 6, "phase": "ai_continuation", "fitness": 0.72,
             "accepted_as_best": False},
        ],
    }
    report = _report_for_archive(store, archive)
    assert report["metric_source"] == "report"
    # The archived file really was written at global epoch 6, not epoch 5.
    assert report["best_checkpoint_epoch"] == 6
    assert report["result"]["best_epoch"] == 5  # stopping epoch stays its own fact
    assert report["model_binding"]["basis"] == "archived_checkpoint"
    assert report["model_binding"]["identity"] == "recorded_save"
    assert report["model_binding"]["best"]["checkpoint_epoch"] == 6
    assert report["model_binding"]["archived_phase"] == "ai_continuation"
    # The run's historical highest metric is exposed separately, never as the
    # archived model's metrics.
    assert report["model_binding"]["history_best"]["fitness"] == 0.8
    assert report["best_metrics"]["map50"] == 0.72


def test_an_unbound_archive_never_borrows_the_stopping_epoch(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")
    archive = {
        "selection_rule": "final_segment_best_else_last",
        "archived_phase": "training",
        "best": {"identity": "unrecorded", "role": "best", "file_name": "run_best.pt",
                 "size_bytes": 4096, "phase": "training"},
    }
    report = _report_for_archive(store, archive)
    assert report["metric_source"] == "report"
    assert report["best_checkpoint_epoch"] is None
    assert report["model_binding"]["identity"] == "unrecorded"
    assert any("checkpoint" in value or "归档" in value for value in report["warnings"])


def test_the_reader_keeps_previous_attempts_as_history(tmp_path):
    import sqlite3

    store = ArtifactStore(tmp_path / "artifacts")
    store.atomic_write_json("t", "result.json", {
        "training_report": {
            "best_metrics": {"metrics/mAP50(B)": 0.72},
            "model_archive": {
                "selection_rule": "final_segment_best_else_last",
                "archived_phase": "training",
                "best": {"identity": "recorded_save", "role": "best",
                         "file_name": "run_best.pt", "size_bytes": 10,
                         "phase": "training", "checkpoint_epoch": 1},
            },
        },
        "completed_epochs": 1,
        "current_epoch": 1,
    })
    metrics = store.artifact_path("t", "training-metrics.sqlite3")
    db = sqlite3.connect(metrics)
    try:
        db.execute("CREATE TABLE summary(id INTEGER PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO summary VALUES(1,?)", (json.dumps({
            "attempt": 2, "attempt_isolated_from": 1,
            "previous_attempts": [{
                "attempt": 1, "best_epoch": 5, "best_epoch_fitness": 0.9,
                "best_checkpoint_epoch": 5, "best_checkpoint_fitness": 0.9,
            }],
        }),))
        db.execute("CREATE TABLE epochs(id INTEGER PRIMARY KEY, value TEXT)")
        db.commit()
    finally:
        db.close()
    task = replace(
        TaskRecord.new("t", "p", TaskKind.TRAINING, "payload.json", "training:auto"),
        status=TaskStatus.SUCCEEDED, attempt=2,
    )
    report = report_display("t", task, store, store.root.parent / "missing.json")
    assert report["result"]["attempt"] == 2
    assert report["model_binding"]["current_attempt"] == 2
    previous = report["model_binding"]["attempt_history"]
    assert [row["attempt"] for row in previous] == [1]
    assert previous[0]["best_epoch"] == 5
    assert previous[0]["best_epoch_fitness"] == 0.9
    # The current best is the current attempt's own archived checkpoint.
    assert report["best_checkpoint_epoch"] == 1
