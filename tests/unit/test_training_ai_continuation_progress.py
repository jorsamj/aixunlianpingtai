from __future__ import annotations

import json
from types import SimpleNamespace

import train_worker
from platform_core.training_metrics import TrainingMetrics, read_metrics


class _Telemetry:
    """Test double of the ``TrainingMetrics`` contract used by the Worker.

    It mirrors the real recorder: ``on_epoch_end`` accepts the phase offset and
    publishes the *cumulative* epoch/total, and ``final_eval_active`` is a real
    attribute the Worker callback reads instead of a defaulted ``getattr``.
    """

    def __init__(self):
        self.latest_epoch = None
        self.final_eval_active = False
        self.final_validation = None

    def on_epoch_end(self, trainer, *, epoch_offset=None, phase=None):
        offset = 0 if epoch_offset is None else max(0, int(epoch_offset or 0))
        completed = int(getattr(trainer, "epoch", 0)) + 1 + offset
        total = offset + int(getattr(trainer, "epochs", 2))
        self.latest_epoch = {
            "epoch": completed,
            "phase": phase or "training",
            "epoch_offset": offset,
            "total_epochs": total,
            "elapsed_seconds": 30.0,
            "eta_seconds": 30.0 * max(0, total - completed),
            "images_per_second": 18.0,
            "losses": {"box_loss": 0.4},
            "metrics": {"metrics/mAP50(B)": 0.7},
            "learning_rates": {"lr/pg0": 0.001},
        }

    def record_final_validation(self, trainer):
        self.final_validation = {"phase": "ai_continuation", "metrics": dict(getattr(trainer, "metrics", {}))}


class _Model:
    def __init__(self):
        self.callbacks = {}

    def add_callback(self, event, callback):
        self.callbacks[event] = callback


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_ai_continuation_batch_progress_uses_90_95_and_cumulative_epochs(tmp_path):
    job_file = tmp_path / "job.json"
    job_file.write_text('{"id":"ai-cont","progress_percent":90}', encoding="utf-8")
    trainer = SimpleNamespace(epoch=0, epochs=2)

    train_worker.publish_batch_progress(
        job_file,
        trainer,
        requested_total_epochs=2,
        completed_batches=5,
        total_batches=10,
        phase_start=90.0,
        phase_end=95.0,
        epoch_offset=10,
        display_total_epochs=12,
        item_prefix="AI追加训练",
    )

    job = _read(job_file)
    assert job["progress_percent"] == 91.25
    assert job["current_epoch"] == 11
    assert job["total_epochs"] == 12
    assert job["current_batch"] == 5
    assert job["total_batches"] == 10
    assert job["current_item"] == "AI追加训练 · Epoch 11/12 · Batch 5/10"


def test_ai_continuation_epoch_progress_preserves_cumulative_epoch_truth(tmp_path):
    job_file = tmp_path / "job.json"
    job_file.write_text('{"id":"ai-cont","progress_percent":90}', encoding="utf-8")
    telemetry = _Telemetry()
    trainer = SimpleNamespace(epoch=0, epochs=2)

    progress = train_worker.publish_ai_continuation_epoch_progress(
        job_file,
        telemetry,
        trainer,
        base_completed_epochs=10,
        extra_epochs=2,
    )

    job = _read(job_file)
    assert job["progress_percent"] == 92.5
    assert job["current_epoch"] == 11
    assert job["total_epochs"] == 12
    assert job["current_item"] == "AI追加训练 · Epoch 11/12"
    assert progress["epoch"] == 11
    assert progress["total_epochs"] == 12
    assert progress["phase_epoch"] == 1
    assert progress["phase_total_epochs"] == 2


def test_ai_continuation_model_rebinds_epoch_batch_and_resource_callbacks(tmp_path):
    job_file = tmp_path / "job.json"
    job_file.write_text('{"id":"ai-cont","progress_percent":90}', encoding="utf-8")
    telemetry = _Telemetry()
    model = _Model()
    resource_calls = []

    train_worker.attach_ai_continuation_callbacks(
        model,
        job_file,
        telemetry,
        base_completed_epochs=10,
        extra_epochs=2,
        attach_resource_callbacks=lambda target: resource_calls.append(target),
    )

    assert resource_calls == [model]
    assert "on_fit_epoch_end" in model.callbacks
    assert "on_train_batch_end" in model.callbacks

    batch_trainer = SimpleNamespace(epoch=0, epochs=2, train_loader=[1, 2])
    model.callbacks["on_train_batch_end"](batch_trainer)
    batch_job = _read(job_file)
    assert batch_job["progress_percent"] == 91.25
    assert batch_job["current_item"] == "AI追加训练 · Epoch 11/12 · Batch 1/2"

    model.callbacks["on_fit_epoch_end"](SimpleNamespace(epoch=0, epochs=2))
    epoch_job = _read(job_file)
    assert epoch_job["progress_percent"] == 92.5
    assert epoch_job["current_item"] == "AI追加训练 · Epoch 11/12"


# --- Real recorder contract -------------------------------------------------
# The double above only mirrors the interface. These cases drive the actual
# ``TrainingMetrics`` recorder so the Worker/recorder contract (cumulative
# epoch, phase total, final_eval guard) is proven by production code.


class _Dataset:
    def __len__(self):
        return 4


class _Loader:
    def __init__(self):
        self.dataset = _Dataset()
        self.batch_size = 1


class _RealTrainer:
    def __init__(self, epoch=0, total=2, metrics=None):
        self.epoch = epoch
        self.epochs = total
        self.train_loader = _Loader()
        self.metrics = metrics if metrics is not None else {"metrics/mAP50(B)": 0.7}


def _recorder(tmp_path):
    return TrainingMetrics(
        tmp_path / "training-metrics.sqlite3", {"resolved_batch": 1}, attempt=1,
    )


def test_the_real_recorder_reports_ten_base_plus_two_continuation_epochs(tmp_path):
    recorder = _recorder(tmp_path)
    base = _RealTrainer(total=10)
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    for index in range(10):
        base.epoch = index
        recorder.on_epoch_end(base)
    assert recorder.latest_epoch["epoch"] == 10
    assert recorder.latest_epoch["total_epochs"] == 10

    job_file = tmp_path / "job.json"
    job_file.write_text('{"id":"ai-cont","progress_percent":90}', encoding="utf-8")
    continuation = _RealTrainer(epoch=0, total=2)
    recorder.bind_trainer(continuation, epoch_offset=10, phase="ai_continuation")

    progress = train_worker.publish_ai_continuation_epoch_progress(
        job_file, recorder, continuation,
        base_completed_epochs=10, extra_epochs=2,
    )

    job = _read(job_file)
    summary = read_metrics(recorder.path)
    # The first continuation epoch is global epoch 11 of 12, never 1/2 or 11/11.
    assert (job["current_epoch"], job["total_epochs"]) == (11, 12)
    assert job["progress_percent"] == 92.5
    assert (progress["epoch"], progress["total_epochs"]) == (11, 12)
    assert (progress["phase_epoch"], progress["phase_total_epochs"]) == (1, 2)
    # SQLite, the job record and the batch progress agree on the same identity.
    assert summary["latest_epoch"]["epoch"] == 11
    assert summary["latest_epoch"]["total_epochs"] == 12
    assert summary["latest_epoch"]["phase"] == "ai_continuation"
    assert job["training_progress"]["epoch"] == summary["latest_epoch"]["epoch"]
    assert job["training_progress"]["total_epochs"] == summary["latest_epoch"]["total_epochs"]

    train_worker.publish_batch_progress(
        job_file, continuation, requested_total_epochs=2,
        completed_batches=1, total_batches=2,
        phase_start=90.0, phase_end=95.0,
        epoch_offset=10, display_total_epochs=12, item_prefix="AI追加训练",
    )
    assert _read(job_file)["current_item"] == "AI追加训练 · Epoch 11/12 · Batch 1/2"


def test_the_real_recorder_does_not_turn_a_stopped_continuation_into_completed_epochs(tmp_path):
    recorder = _recorder(tmp_path)
    base = _RealTrainer(total=10)
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    for index in range(10):
        base.epoch = index
        recorder.on_epoch_end(base)

    job_file = tmp_path / "job.json"
    job_file.write_text('{"id":"ai-cont","progress_percent":90}', encoding="utf-8")
    continuation = _RealTrainer(epoch=0, total=2)
    recorder.bind_trainer(continuation, epoch_offset=10, phase="ai_continuation")
    train_worker.publish_ai_continuation_epoch_progress(
        job_file, recorder, continuation,
        base_completed_epochs=10, extra_epochs=2,
    )
    # Early stop after the first extra epoch: the second planned epoch never runs.
    job = _read(job_file)
    history = read_metrics(recorder.path, include_history=True)
    assert [row["epoch"] for row in history["epochs"] if row["phase"] == "ai_continuation"] == [11]
    assert job["current_epoch"] == 11
    assert job["total_epochs"] == 12  # the plan is still 12; only 11 were executed
    assert all(row["epoch"] != 12 for row in history["epochs"])


def test_the_real_recorder_guard_exposes_final_eval_state(tmp_path):
    recorder = _recorder(tmp_path)
    trainer = _RealTrainer(epoch=0, total=1)
    seen = {}

    def fake_final_eval():
        seen["active_inside"] = recorder.final_eval_active
        trainer.epoch += 1  # exactly what BaseTrainer.final_eval does
        recorder.record_final_validation(trainer)

    trainer.final_eval = fake_final_eval
    recorder.bind_trainer(trainer)
    trainer.final_eval()

    assert seen["active_inside"] is True
    assert recorder.final_eval_active is False
    assert read_metrics(recorder.path, include_history=True)["epochs"] == []
    assert read_metrics(recorder.path)["final_validation"]["metrics"] == {
        "metrics/mAP50(B)": 0.7,
    }


def test_the_continuation_callback_keeps_final_eval_out_of_the_epoch_curve(tmp_path):
    job_file = tmp_path / "job.json"
    job_file.write_text('{"id":"ai-cont","progress_percent":90}', encoding="utf-8")
    recorder = _recorder(tmp_path)
    trainer = _RealTrainer(epoch=0, total=2)
    best = tmp_path / "cont-best.pt"
    best.write_bytes(b"real-continuation-best")
    trainer.best = best

    def fake_final_eval():
        trainer.epoch += 1
        trainer.metrics = {"metrics/mAP50(B)": 0.61}
        model.callbacks["on_fit_epoch_end"](trainer)

    trainer.final_eval = fake_final_eval
    recorder.bind_trainer(trainer, epoch_offset=10, phase="ai_continuation")
    model = _Model()
    train_worker.attach_ai_continuation_callbacks(
        model, job_file, recorder,
        base_completed_epochs=10, extra_epochs=2,
        attach_resource_callbacks=lambda target: None,
    )

    model.callbacks["on_fit_epoch_end"](trainer)
    job_after_epoch = _read(job_file)
    trainer.final_eval()
    job_after_final_eval = _read(job_file)

    assert job_after_epoch["current_epoch"] == 11
    # final_eval is validation of the saved best model, not a 12th training epoch.
    assert job_after_final_eval["current_epoch"] == 11
    assert job_after_final_eval["total_epochs"] == 12
    history = read_metrics(recorder.path, include_history=True)
    assert [row["epoch"] for row in history["epochs"]] == [11]
    assert history["final_validation"]["phase"] == "ai_continuation"
