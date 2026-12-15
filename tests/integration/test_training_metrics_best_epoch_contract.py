"""Real-Ultralytics recorder/report contract.

These cases need the pinned training runtime (torch, torchvision,
``ultralytics==8.4.127``). They are executed by
``remote-training-runtime.yml`` -> ``ultralytics-loader-contract`` so the
lightweight reader suite (``algorithm-sql-store.yml``) stays torch-free.

Ultralytics 8.4.127 ``BaseTrainer`` has no ``best_epoch`` attribute: it calls
``self.stopper(epoch + 1, self.fitness)`` before ``on_fit_epoch_end`` and
``EarlyStopping`` stores that 1-based value in ``stopper.best_epoch``.
"""
from dataclasses import replace

from ultralytics.utils.torch_utils import EarlyStopping

from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus
from platform_core.task_runtime.artifacts import ArtifactStore
from platform_core.training_metrics import TrainingMetrics, read_metrics
from platform_core.training_reader_views import report_display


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

    def __init__(self, epoch, stopper=None, total=2, metrics=None):
        self.epoch = epoch
        self.epochs = total
        self.train_loader = _Loader()
        self.metrics = metrics if metrics is not None else {"metrics/mAP50(B)": 0.5}
        if stopper is not None:
            self.stopper = stopper


def _recorder(tmp_path, attempt=None):
    return TrainingMetrics(tmp_path / "training-metrics.sqlite3", {"resolved_batch": 1}, attempt=attempt)


def test_the_real_early_stopping_best_epoch_is_recorded(tmp_path):
    stopper = EarlyStopping(patience=0)
    assert stopper.best_epoch == 0
    stopper(1, 0.42)  # exactly what BaseTrainer._do_train does (1-based epoch)
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper))
    assert read_metrics(recorder.path)["best_epoch"] == 1


def test_a_later_improvement_records_the_later_one_based_epoch(tmp_path):
    stopper = EarlyStopping(patience=0)
    stopper(2, 0.31)
    stopper(3, 0.55)
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(2, stopper, total=4))
    assert read_metrics(recorder.path)["best_epoch"] == 3
    assert recorder.latest_epoch["epoch"] == 3


def test_an_unknown_early_stopping_epoch_stays_unknown(tmp_path):
    stopper = EarlyStopping(patience=0)  # no fitness has ever improved
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper))
    summary = read_metrics(recorder.path)
    assert "best_epoch" not in summary, summary
    # The epoch row itself is still recorded; only the best identity is unknown.
    assert recorder.latest_epoch["epoch"] == 1


def test_a_validationless_epoch_never_fabricates_a_best_epoch(tmp_path):
    stopper = EarlyStopping(patience=0)
    assert stopper(1, None) is False  # val=False: EarlyStopping ignores the call
    recorder = _recorder(tmp_path, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper))
    assert "best_epoch" not in read_metrics(recorder.path)


def test_attempt_stays_bound_to_the_recorded_best_epoch(tmp_path):
    stopper = EarlyStopping(patience=0)
    stopper(4, 0.8)
    recorder = _recorder(tmp_path, attempt=7)
    recorder.on_epoch_end(_Trainer(3, stopper, total=4))
    summary = read_metrics(recorder.path)
    assert summary["attempt"] == 7
    assert summary["best_epoch"] == 4
    history = read_metrics(recorder.path, include_history=True)
    assert history["epochs"][-1]["attempt"] == 7
    assert history["epochs"][-1]["epoch"] == 4


def test_the_reader_consumes_the_best_epoch_the_recorder_actually_wrote(tmp_path):
    """End to end: real EarlyStopping -> recorder SQLite -> formal report."""
    store = ArtifactStore(tmp_path / "artifacts")
    path = store.artifact_path("t", "training-metrics.sqlite3")
    stopper = EarlyStopping(patience=0)
    stopper(1, 0.37)
    recorder = TrainingMetrics(path, {"resolved_batch": 1}, attempt=1)
    recorder.on_epoch_end(_Trainer(0, stopper, total=1, metrics={"metrics/mAP50(B)": 0.37}))
    store.atomic_write_json("t", "result.json", {"current_epoch": 1, "training_report": {"metrics": {}}})
    task = replace(TaskRecord.new("t", "p", TaskKind.TRAINING, "payload.json", "training:auto"),
                   status=TaskStatus.SUCCEEDED)
    report = report_display("t", task, store, tmp_path / "missing.json")
    assert report["metric_source"] == "history", report["metric_source"]
    assert report["result"]["best_epoch"] == 1
    assert report["result"]["final_epoch"] == 1
    assert report["best_metrics"]["map50"] == 0.37
    assert report["final_metrics"]["map50"] == 0.37
    assert report["history_source"] == "telemetry"


class _SavingTrainer(_Trainer):
    """Real EarlyStopping plus Ultralytics' own best.pt save condition."""

    def __init__(self, epoch, stopper, best_path, fitness):
        super().__init__(epoch, stopper)
        self.best = best_path
        self.best_fitness = fitness
        self.fitness = fitness
        self.saved = []

    def save_model(self):
        stamp = f"epoch-{int(self.epoch) + 1}".encode()
        self.best.write_bytes(stamp)
        self.saved.append(int(self.epoch) + 1)
        return True


def test_a_positive_fitness_tie_records_the_epoch_actually_saved(tmp_path):
    """EarlyStopping keeps the earlier epoch; Ultralytics re-saves best.pt on a tie."""
    best = tmp_path / "best.pt"
    stopper = EarlyStopping(patience=0)
    stopper(1, 0.2)
    stopper(2, 0.6)
    stopper(3, 0.6)  # equal fitness: stopper keeps epoch 2, best.pt moves to 3
    assert stopper.best_epoch == 2
    trainer = _SavingTrainer(2, stopper, best, fitness=0.6)
    recorder = _recorder(tmp_path, attempt=1)
    recorder.bind_trainer(trainer)
    trainer.save_model()  # what BaseTrainer.save_model does when best_fitness == fitness
    # BaseTrainer runs save_model before the on_fit_epoch_end callback.
    recorder.on_epoch_end(trainer)
    summary = read_metrics(recorder.path)
    assert summary["best_epoch"] == 2, summary
    assert summary["best_checkpoint_epoch"] == 3, summary
    assert summary["best_checkpoint_phase"] == "training"


def test_the_final_eval_reentry_is_evidence_not_an_extra_epoch(tmp_path):
    trainer = _Trainer(0, EarlyStopping(patience=0))
    recorder = _recorder(tmp_path, attempt=1)
    recorder.bind_trainer(trainer)

    def fake_final_eval():
        recorder.final_eval_active = True
        try:
            trainer.epoch += 1  # exactly what BaseTrainer.final_eval does
            assert recorder.final_eval_active is True
            recorder.record_final_validation(trainer)
        finally:
            recorder.final_eval_active = False

    trainer.final_eval = fake_final_eval
    trainer.final_eval()
    summary = read_metrics(recorder.path)
    assert summary["final_validation"]["metrics"] == {"metrics/mAP50(B)": 0.5}
    assert read_metrics(recorder.path, include_history=True)["epochs"] == []


def test_the_continuation_phase_writes_global_epochs_without_hijacking_the_best(tmp_path):
    base_best = EarlyStopping(patience=0)
    base_best(2, 0.8)
    recorder = _recorder(tmp_path, attempt=2)
    recorder.bind_trainer(_Trainer(1, base_best, total=2), epoch_offset=0, phase="training")
    recorder.on_epoch_end(_Trainer(1, base_best, total=2))
    # The continuation trainer has its own EarlyStopping: a weaker best must not win.
    phase_best = EarlyStopping(patience=0)
    phase_best(1, 0.3)
    continuation = _Trainer(0, phase_best, total=1)
    recorder.bind_trainer(continuation, epoch_offset=2, phase="ai_continuation")
    recorder.on_epoch_end(continuation, epoch_offset=2, phase="ai_continuation")
    history = read_metrics(recorder.path, include_history=True)
    assert [row["epoch"] for row in history["epochs"]] == [2, 3]
    assert [row["phase"] for row in history["epochs"]] == ["training", "ai_continuation"]
    assert history["best_epoch"] == 2
    assert history["best_epoch_phase"] == "training"


# --- Real CPU training: the archive contract -------------------------------
# Simulated saves prove the recorder logic; only a real Ultralytics run proves
# that the file the trainer writes is the file the recorder binds and the file
# the formal report later delivers.


def _write_real_dataset(root):
    from PIL import Image

    for split in ("train", "val"):
        (root / "images" / split).mkdir(parents=True, exist_ok=True)
        (root / "labels" / split).mkdir(parents=True, exist_ok=True)
        for index in range(2):
            Image.new("RGB", (64, 64), (index * 40 % 255, 90, 160)).save(
                root / "images" / split / f"{index}.jpg")
            (root / "labels" / split / f"{index}.txt").write_text(
                "0 0.5 0.5 0.4 0.4\n", encoding="utf-8")
    data = root / "data.yaml"
    data.write_text(
        "\n".join([
            f"path: {root.as_posix()}",
            "train: images/train",
            "val: images/val",
            "names:",
            "  0: person",
        ]) + "\n",
        encoding="utf-8",
    )
    return data


def test_a_real_cpu_training_binds_the_archived_best_to_its_recorded_save(tmp_path):
    from platform_core.training_metrics import checkpoint_binding, read_metrics
    from ultralytics import YOLO

    data = _write_real_dataset(tmp_path / "dataset")
    recorder = TrainingMetrics(
        tmp_path / "metrics" / "training-metrics.sqlite3", {"resolved_batch": 1}, attempt=1,
    )

    def on_train_start(trainer):
        recorder.bind_trainer(trainer, epoch_offset=0, phase="training")

    def on_fit_epoch_end(trainer):
        # Production callback shape: final_eval is validation evidence recorded by
        # the recorder from the completed call, not an epoch.
        if recorder.final_eval_active:
            return
        recorder.on_epoch_end(trainer, epoch_offset=0, phase="training")

    model = YOLO("yolo11n.yaml")  # structure-only fixture: no download
    model.add_callback("on_train_start", on_train_start)
    model.add_callback("on_fit_epoch_end", on_fit_epoch_end)
    model.train(
        data=str(data), epochs=1, imgsz=64, batch=1, workers=0, device="cpu",
        amp=False, plots=False, cache=False, project=str(tmp_path / "runs"),
        name="archive", exist_ok=True, verbose=False, deterministic=True, seed=0,
    )

    run_dir = tmp_path / "runs" / "archive"
    best = run_dir / "weights" / "best.pt"
    last = run_dir / "weights" / "last.pt"
    assert best.is_file() and last.is_file()

    summary = read_metrics(recorder.path, include_history=True)
    assert summary["best_epoch"] == 1
    assert summary["best_checkpoint_epoch"] == 1
    assert summary["best_checkpoint_phase"] == "training"
    assert [row["epoch"] for row in summary["epochs"]] == [1]
    # Both real lifecycle wrappers were installed on the actual trainer.
    assert summary["recorder_capabilities"] == {
        "final_eval_guard": True, "checkpoint_recorder": True,
    }

    binding = checkpoint_binding(best, summary)
    # final_eval strips the optimizer from best.pt before validating it, so the
    # archived bytes can be that rewritten copy. It must still bind to the real
    # recorded save epoch, never to an invented one.
    assert binding["identity"] in {"recorded_save", "final_validation_model"}, binding
    assert binding["evidence"] in {"checkpoint_history", "final_validation"}, binding
    assert binding["phase"] == "training"
    assert binding["checkpoint_epoch"] == 1
    # last.pt has its own recorded save identity; it must bind to its real
    # epoch, not borrow the best checkpoint's epoch.
    last_binding = checkpoint_binding(last, summary, role="last")
    assert last_binding["identity"] == "post_save_rewrite", last_binding
    assert last_binding["evidence"] == "last_checkpoint_history", last_binding
    assert last_binding["checkpoint_epoch"] == 1, last_binding
    assert last_binding["phase"] == "training", last_binding
    assert last_binding["rewritten_by_final_eval"] is True, last_binding

    # The final validation belongs to the very files that were archived.
    saved = summary["checkpoint_history"][-1]
    final = summary["final_validations"][-1]
    assert final["phase"] == "training"
    assert final["checkpoint"]["size_bytes"] == best.stat().st_size
    assert final["checkpoint"]["mtime_ns"] == best.stat().st_mtime_ns
    if binding["identity"] == "final_validation_model":
        assert binding["rewritten_by_final_eval"] is True
        assert final["checkpoint"]["rewritten_by_final_eval"] is True
        assert final["checkpoint"]["checkpoint_epoch"] == saved["epoch"] == 1
        assert (final["checkpoint"]["size_bytes"], final["checkpoint"]["mtime_ns"]) != (
            saved["size_bytes"], saved["mtime_ns"])
