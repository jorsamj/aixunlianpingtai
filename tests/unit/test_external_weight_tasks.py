from pathlib import Path

from platform_core.task_runtime import TaskKind
from platform_core.worker_registry import resolve_worker_registration


def test_external_weight_download_worker_registration(tmp_path: Path):
    registration = resolve_worker_registration(tmp_path, {"external-weights"})
    assert TaskKind.EXTERNAL_WEIGHT_DOWNLOAD in registration.handlers
    assert "external.weight.download" in registration.capabilities
    assert registration.handlers[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD].data_dir == tmp_path.resolve()
