"""The best epoch must come from the real Ultralytics EarlyStopping owner.

Ultralytics 8.4.127 ``BaseTrainer`` has no ``best_epoch`` attribute; it calls
``self.stopper(epoch + 1, self.fitness)`` before ``on_fit_epoch_end``, and
``EarlyStopping`` stores that 1-based value in ``stopper.best_epoch``.
"""
import json

from ultralytics.utils.torch_utils import EarlyStopping

from platform_core.training_metrics import TrainingMetrics, read_metrics


class _Dataset:
    def __init__(self, size=4):
        self.size = size

    def __len__(self):
        return self.size


class _Loader:
    def __init__(self, size=4, batch=1):
        self.dataset = _Dataset(size)
        self.batch_size = batch


class _Trainer:
    """Minimal trainer surface used by ``on_epoch_end``; no best_epoch attribute."""

    def __init__(self, epoch, stopper=None, total=2):
        self.epoch = epoch
        self.epochs = total
        self.train_loader = _Loader()
        self.metrics = {"metrics/mAP50(B)": 0.5}
        if stopper is not None:
            self.stopper = stopper


def _summary(path):
    return read_metrics(path)


def _recorder(tmp_path, attempt=None):
    return TrainingMetrics(tmp_path / "training-metrics.sqlite3", {"resolved_batch": 1}, attempt=attempt)


def test_the_real_early_stopping_best_epoch_is_recorded(tmp_path):
    stopper = EarlyStopping(patience=0)
    assert stopper.best_epoch == 0
    stopper(1, 0.42)  # exactly what BaseTrainer._do_train does (1-based epoch)
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper))
    assert _summary(recorder.path)["best_epoch"] == 1


def test_a_later_improvement_records_the_later_one_based_epoch(tmp_path):
    stopper = EarlyStopping(patience=0)
    stopper(2, 0.31)
    stopper(3, 0.55)
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(2, stopper, total=4))
    assert _summary(recorder.path)["best_epoch"] == 3
    assert recorder.latest_epoch["epoch"] == 3


def test_an_unknown_early_stopping_epoch_stays_unknown(tmp_path):
    stopper = EarlyStopping(patience=0)  # no fitness has ever improved
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper))
    summary = _summary(recorder.path)
    assert "best_epoch" not in summary, summary
    # The epoch row itself is still recorded; only the best identity is unknown.
    assert recorder.latest_epoch["epoch"] == 1


def test_a_validationless_epoch_never_fabricates_a_best_epoch(tmp_path):
    stopper = EarlyStopping(patience=0)
    assert stopper(1, None) is False  # val=False: EarlyStopping ignores the call
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper))
    assert "best_epoch" not in _summary(recorder.path)


def test_attempt_stays_bound_to_the_recorded_best_epoch(tmp_path):
    stopper = EarlyStopping(patience=0)
    stopper(4, 0.8)
    recorder = _recorder(tmp_path, attempt=7)
    recorder.on_epoch_end(_Trainer(3, stopper, total=4))
    summary = _summary(recorder.path)
    assert summary["attempt"] == 7
    assert summary["best_epoch"] == 4
    history = read_metrics(recorder.path, include_history=True)
    assert history["epochs"][-1]["attempt"] == 7
    assert history["epochs"][-1]["epoch"] == 4
