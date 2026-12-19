"""Training epoch coordinates, phase identity and final-validation isolation.

Deliberately torch-free: the real-Ultralytics cases live in
``tests/integration/test_training_metrics_best_epoch_contract.py``.
"""
from types import SimpleNamespace

from platform_core.training_metrics import TrainingMetrics, read_metrics


class _Dataset:
    def __len__(self):
        return 4


class _Loader:
    def __init__(self):
        self.dataset = _Dataset()
        self.batch_size = 1


class _Trainer:
    def __init__(self, epoch, stopper=None, total=2, metrics=None):
        self.epoch = epoch
        self.epochs = total
        self.train_loader = _Loader()
        self.metrics = metrics if metrics is not None else {"metrics/mAP50(B)": 0.5}
        if stopper is not None:
            self.stopper = stopper


def _recorder(tmp_path, attempt=None):
    return TrainingMetrics(tmp_path / "training-metrics.sqlite3", {"resolved_batch": 1}, attempt=attempt)


def _stopper(best_epoch, best_fitness):
    return SimpleNamespace(best_epoch=best_epoch, best_fitness=best_fitness)


def test_a_continuation_phase_writes_global_epochs_and_its_own_phase(tmp_path):
    recorder = _recorder(tmp_path, attempt=2)
    trainer = _Trainer(0, _stopper(1, 0.4), total=1)
    recorder.bind_trainer(trainer, epoch_offset=2, phase="ai_continuation")
    recorder.on_epoch_end(trainer, epoch_offset=2, phase="ai_continuation")
    row = recorder.latest_epoch
    assert (row["epoch"], row["phase"], row["epoch_offset"]) == (3, "ai_continuation", 2)
    assert read_metrics(recorder.path)["best_epoch"] == 3
    assert read_metrics(recorder.path)["best_epoch_phase"] == "ai_continuation"


def test_a_weaker_phase_never_replaces_the_recorded_best(tmp_path):
    recorder = _recorder(tmp_path, attempt=1)
    base = _Trainer(1, _stopper(2, 0.8), total=2)
    recorder.bind_trainer(base, epoch_offset=0, phase="training")
    recorder.on_epoch_end(base)
    continuation = _Trainer(0, _stopper(1, 0.3), total=1)
    recorder.on_epoch_end(continuation, epoch_offset=2, phase="ai_continuation")
    summary = read_metrics(recorder.path)
    assert summary["best_epoch"] == 2
    assert summary["best_epoch_phase"] == "training"
    assert summary["best_epoch_fitness"] == 0.8


def test_final_validation_is_recorded_without_an_epoch_row(tmp_path):
    recorder = _recorder(tmp_path, attempt=1)
    trainer = _Trainer(0, _stopper(1, 0.5), total=1)
    recorder.bind_trainer(trainer)
    trainer.epoch += 1  # BaseTrainer.final_eval increments before the callback
    recorder.record_final_validation(trainer)
    summary = read_metrics(recorder.path)
    assert summary["final_validation"]["metrics"] == {"metrics/mAP50(B)": 0.5}
    assert read_metrics(recorder.path, include_history=True)["epochs"] == []


def test_binding_a_trainer_twice_does_not_double_wrap_its_lifecycle(tmp_path):
    recorder = _recorder(tmp_path, attempt=1)
    trainer = _Trainer(0, _stopper(1, 0.5), total=1)
    trainer.final_eval = lambda: "original"
    trainer.save_model = lambda: "saved"
    recorder.bind_trainer(trainer, epoch_offset=0, phase="training")
    guarded, saving = trainer.final_eval, trainer.save_model
    recorder.bind_trainer(trainer, epoch_offset=0, phase="training")
    assert trainer.final_eval is guarded
    assert trainer.save_model is saving
    assert trainer._platform_metrics_bound is recorder
    # The persisted capability record proves both wrappers were really installed.
    assert read_metrics(recorder.path)["recorder_capabilities"] == {
        "final_eval_guard": True, "checkpoint_recorder": True,
    }
